"""Offline storage, identity and application regressions with real transactions."""
import copy
import os
import tempfile
import threading
import unittest
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch
from storage import Repository, ConflictError
from job_identity import job_key, job_clone_key, clean_job_url, is_job_already_shown
from migrate_history import convert
from feedback import match_feedback, reject_job, normalize_feedback
from application_service import send_once, match_reply, record_reply
from analytics import consolidated


class PersistenceTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.env = patch.dict(os.environ, {'DATABASE_URL':'', 'JOB_HUNTER_DB':str(Path(self.temp.name)/'db.sqlite3')})
        self.env.start()
        self.repo = Repository()

    def tearDown(self):
        self.env.stop()
        self.temp.cleanup()

    def test_unrelated_concurrent_edits_and_deletion_survive(self):
        self.repo.mutate(lambda d:d['job_tracker'].update({'a':{'status':'applied'},'b':{'status':'alerted'}}))
        first, second = self.repo.load(), self.repo.load()
        del first['job_tracker']['a']
        self.repo.save(first)
        second['job_tracker']['b']['status'] = 'offer'
        self.repo.save(second)
        self.assertEqual(self.repo.load()['job_tracker'], {'b':{'status':'offer'}})

    def test_conflicting_status_is_not_silently_overwritten(self):
        self.repo.mutate(lambda d:d['job_tracker'].update({'a':{'status':'applied'}}))
        first, second = self.repo.load(), self.repo.load()
        first['job_tracker']['a']['status'] = 'offer'
        second['job_tracker']['a']['status'] = 'replied'
        self.repo.save(first)
        with self.assertRaises(ConflictError):
            self.repo.save(second)

    def test_repeated_batch_save_preserves_nested_references(self):
        data = self.repo.load(); jobs = data['shown_jobs']
        jobs['a'] = {'title':'one'}; self.repo.save(data)
        jobs['b'] = {'title':'two'}; self.repo.save(data)
        self.assertEqual(len(self.repo.load()['shown_jobs']),2)

    def test_transaction_rolls_back_on_error(self):
        def fail(data):
            data['shown_jobs']['bad'] = {}
            raise ValueError('stop')
        with self.assertRaises(ValueError):
            self.repo.mutate(fail)
        self.assertFalse(self.repo.load()['shown_jobs'])

    def test_parallel_senders_claim_only_once(self):
        calls = []
        def sender(*args, **kwargs):
            calls.append(kwargs['message_id'])
            return True, 'Success'
        with ThreadPoolExecutor(max_workers=4) as pool:
            results=list(pool.map(lambda _:send_once('indeed:a','hr@company.test','Engineer','Company','Hi',sender),range(4)))
        self.assertEqual(len(calls),1)
        self.assertEqual(sum(ok for ok,_ in results),1)
        self.assertEqual(self.repo.load()['job_tracker']['indeed:a']['status'],'applied')

    def test_uncertain_delivery_is_never_automatically_retried(self):
        def sender(*args, **kwargs):
            raise TimeoutError()
        send_once('job','hr@company.test','Engineer','Company','Hi',sender)
        with patch('email_sender.send_application_email') as send:
            self.assertFalse(send_once('job','hr@company.test','Engineer','Company','Hi',send)[0])
            send.assert_not_called()
        self.assertEqual(next(iter(self.repo.load()['applications'].values()))['status'],'uncertain')

    def test_different_roles_at_same_recruiter_are_separate(self):
        sender=lambda *a,**kw:(True,'Success')
        self.assertTrue(send_once('job1','hr@company.test','Engineer','Company','Hi',sender)[0])
        self.assertTrue(send_once('job2','hr@company.test','Engineer','Company','Hi',sender)[0])

    def test_reply_requires_exact_thread_and_preserves_offer(self):
        app={'id':'app1','job_id':'j1','message_id':'<sent@test>'}
        apps={'app1':app}
        self.assertIsNone(match_reply({'From':'hr@company.test','Subject':'Company application'},apps))
        self.assertEqual(match_reply({'References':'<sent@test>'},apps),app)
        self.repo.mutate(lambda d:d['job_tracker'].update({'j1':{'status':'offer'},'j2':{'status':'applied'}}))
        self.assertTrue(record_reply(app,'<reply@test>',{'body_snippet':'Hello'}))
        self.assertFalse(record_reply(app,'<reply@test>',{'body_snippet':'Hello'}))
        states=self.repo.load()['job_tracker']
        self.assertEqual(states['j1']['status'],'offer')
        self.assertEqual(states['j2']['status'],'applied')

    def test_platform_ids_and_indeed_query_ids_do_not_collide(self):
        self.assertNotEqual(job_key(link='https://linkedin.com/jobs/view/123456'),job_key(link='https://naukri.com/job-123456'))
        self.assertNotEqual(job_key(link='https://indeed.com/viewjob?jk=one'),job_key(link='https://indeed.com/viewjob?jk=two'))
        self.assertEqual(clean_job_url('https://indeed.com/viewjob?jk=one&utm_source=x'),'https://indeed.com/viewjob?jk=one')
        self.assertFalse(is_job_already_shown('Engineer','Company','https://indeed.com/viewjob?jk=two',{'old':{'title':'Engineer','company':'Company','link':'https://indeed.com/viewjob?jk=one'}})[0])

    def test_recruiter_named_naukri_clones_share_one_opening_identity(self):
        titles = [
            'Data Annotation',
            'Data Annotation (Fresher)',
            'Data Annotation(Freshers Only )- HR Anumita',
            'Data Annotation(Freshers Only )- HR Shaeesta',
        ]
        keys = {job_clone_key(title, 'Wipro', 'Kolkata') for title in titles}
        self.assertEqual(len(keys), 1)
        shown = {
            'naukri:first': {
                'title': titles[0], 'company': 'Wipro', 'location': 'Kolkata',
                'link': 'https://www.naukri.com/job-listings-data-annotation-wipro-021126021972'
            }
        }
        duplicate = is_job_already_shown(
            titles[-1], 'Wipro',
            'https://www.naukri.com/job-listings-data-annotation-hr-shaeesta-021126024602',
            shown, 'Kolkata'
        )
        self.assertTrue(duplicate[0])
        self.assertIn('Duplicate role/company/location', duplicate[1])
        self.assertNotEqual(
            job_clone_key(titles[-1], 'Wipro', 'Kolkata'),
            job_clone_key(titles[-1], 'Wipro', 'Hyderabad')
        )

    def test_naukri_searches_are_same_day_and_newest_first(self):
        from local_scraper import naukri_posted_age, naukri_search_urls
        with patch.dict(os.environ, {'NAUKRI_JOB_AGE_DAYS':'1', 'NAUKRI_EXPERIENCE_YEARS':'1'}):
            urls = naukri_search_urls('all')
        self.assertGreaterEqual(len(urls), 10)
        self.assertTrue(all('jobAge=1' in url and 'sort=f' in url and 'experience=1' in url for _, url in urls))
        self.assertTrue(naukri_posted_age('12 minutes ago')[2])
        self.assertTrue(naukri_posted_age('3 hours ago')[2])
        self.assertTrue(naukri_posted_age('Today')[2])
        self.assertFalse(naukri_posted_age('1 day ago')[2])

    def test_local_sources_are_combined_without_losing_source_results(self):
        import local_scraper
        naukri_job = {'title':'AI Engineer', 'source':'Naukri'}
        indeed_job = {'title':'ML Engineer', 'source':'Indeed'}
        with patch.object(local_scraper, 'fetch_naukri_jobs', return_value=[naukri_job]) as naukri, \
             patch.object(local_scraper, 'fetch_indeed_jobs', return_value=[indeed_job]) as indeed:
            jobs = local_scraper.fetch_all_local_jobs('engineering')
        self.assertEqual(jobs, [naukri_job, indeed_job])
        naukri.assert_called_once_with(max_results=30, track='engineering')
        indeed.assert_called_once_with(max_results=20, track='engineering')

    def test_public_ats_parsers_use_stable_documented_fields(self):
        from ats_scraper import board_endpoint, parse_board_jobs
        greenhouse={'company':'Acme','ats':'greenhouse','slug':'acme'}
        self.assertEqual(
            board_endpoint(greenhouse),
            'https://boards-api.greenhouse.io/v1/boards/acme/jobs?content=true'
        )
        rows=parse_board_jobs(greenhouse, {'jobs':[{
            'id':1234567, 'title':'AI Engineer', 'location':{'name':'Pune, India'},
            'content':'<p>Build <b>RAG</b> systems.</p>',
            'absolute_url':'https://job-boards.greenhouse.io/acme/jobs/1234567',
            'updated_at':'2026-11-11T04:00:00Z'
        }]})
        self.assertEqual(rows[0]['source_job_id'],'1234567')
        self.assertEqual(rows[0]['description_snippet'],'Build RAG systems.')
        self.assertEqual(job_key(link=rows[0]['direct_link']),'greenhouse:1234567')

        ashby={'company':'Example AI','ats':'ashby','slug':'example-ai'}
        rows=parse_board_jobs(ashby, {'jobs':[{
            'id':'one', 'title':'ML Engineer', 'location':'Bengaluru',
            'descriptionHtml':'<p>Train models</p>', 'isListed':True,
            'jobUrl':'https://jobs.ashbyhq.com/example-ai/2aae524c-a665-4dcb-99a0-2820426bc55e',
            'publishedAt':'2026-11-11T04:00:00Z'
        }, {'id':'hidden','isListed':False}]})
        self.assertEqual(len(rows),1)
        self.assertEqual(job_key(link=rows[0]['direct_link']),'ashby:2aae524c-a665-4dcb-99a0-2820426bc55e')

    def test_ats_scan_keeps_only_fresh_targeted_india_jobs_and_preserves_first_seen(self):
        import ats_scraper
        registry=Path(self.temp.name)/'boards.json'
        registry.write_text('{"boards":[{"company":"Acme","ats":"greenhouse","slug":"acme"}]}',encoding='utf-8')
        timestamp=datetime.now(timezone.utc)
        rows=[
            {'source_job_id':'fresh','title':'AI Engineer','company':'Acme','location':'Pune, India',
             'description_snippet':'Build Python machine learning systems','direct_link':'https://job-boards.greenhouse.io/acme/jobs/1234567',
             'source_time':timestamp.isoformat(),'date_kind':'Updated'},
            {'source_job_id':'old','title':'Machine Learning Engineer','company':'Acme','location':'India',
             'description_snippet':'Build models','direct_link':'https://job-boards.greenhouse.io/acme/jobs/7654321',
             'source_time':(timestamp-timedelta(days=10)).isoformat(),'date_kind':'Updated'},
            {'source_job_id':'foreign','title':'AI Engineer','company':'Acme','location':'New York, USA',
             'description_snippet':'Build models','direct_link':'https://job-boards.greenhouse.io/acme/jobs/9999999',
             'source_time':timestamp.isoformat(),'date_kind':'Updated'},
            {'source_job_id':'irrelevant','title':'Account Executive','company':'Acme','location':'India',
             'description_snippet':'Sell AI products','direct_link':'https://job-boards.greenhouse.io/acme/jobs/8888888',
             'source_time':timestamp.isoformat(),'date_kind':'Updated'},
        ]
        env={'ENABLE_ATS_SCRAPER':'true','ATS_LOOKBACK_HOURS':'72','ATS_INCLUDE_UNDATED':'false'}
        with patch.dict(os.environ,env), patch.object(ats_scraper,'_fetch_board',side_effect=lambda *args:copy.deepcopy(rows)):
            first=ats_scraper.fetch_ats_jobs('engineering',registry)
            second=ats_scraper.fetch_ats_jobs('engineering',registry)
        self.assertEqual([job['title'] for job in first],['AI Engineer'])
        self.assertEqual(first[0]['first_seen_at'],second[0]['first_seen_at'])
        self.assertEqual(len(self.repo.load()['ats_seen']),1)
        self.assertEqual(first[0]['source'],'Company ATS (Greenhouse)')

    def test_ats_registry_rejects_arbitrary_urls_and_unsafe_slugs(self):
        from ats_scraper import load_board_registry
        registry=Path(self.temp.name)/'bad-boards.json'
        registry.write_text('{"boards":[{"company":"Bad","ats":"greenhouse","slug":"../../private"}]}',encoding='utf-8')
        with self.assertRaises(ValueError):
            load_board_registry(registry)

    def test_cloud_collection_includes_direct_ats_jobs(self):
        import ats_scraper
        import hunter
        ats_job={
            'title':'AI Engineer','company':'Acme','location':'Pune, India',
            'source':'Company ATS (Greenhouse)','track':'engineering',
            'direct_link':'https://job-boards.greenhouse.io/acme/jobs/1234567',
            'description_snippet':'Build Python RAG systems','apply_type':'Company Website'
        }
        env={'LOCAL_ONLY_SCRAPERS':'false','ENABLE_LOCAL_SCRAPERS':'false','ENABLE_ATS_SCRAPER':'true'}
        with patch.dict(os.environ,env), \
             patch.object(hunter,'fetch_linkedin_jobs',return_value=[]), \
             patch.object(hunter,'fetch_internshala_jobs',side_effect=AssertionError('Internshala must stay disabled')) as internshala, \
             patch.object(hunter,'fetch_foundit_jobs',side_effect=AssertionError('Foundit must stay disabled')) as foundit, \
             patch.object(hunter,'fetch_jsearch_jobs',return_value=[]), \
             patch.object(ats_scraper,'fetch_ats_jobs',return_value=[ats_job]) as fetch:
            jobs=hunter.fetch_india_jobs(track='engineering')
        self.assertEqual(jobs,[ats_job])
        fetch.assert_called_once_with('engineering')
        internshala.assert_not_called()
        foundit.assert_not_called()

    def test_scoped_feedback_does_not_cross_tracks_or_match_empty_company(self):
        data=self.repo.load()
        reject_job(data,'j','Labeler','Company','Wrong fit','company','annotation')
        self.assertFalse(match_feedback('Engineer','Company','',data['adaptive_feedback'],'engineering')[0])
        self.assertTrue(match_feedback('Labeler','Company','',data['adaptive_feedback'],'annotation')[0])
        self.assertFalse(match_feedback('Labeler','','',data['adaptive_feedback'],'annotation')[0])
        original=copy.deepcopy(data['adaptive_feedback']); normalize_feedback(data['adaptive_feedback'])
        self.assertEqual(original,data['adaptive_feedback'])

    def test_migration_preserves_source_and_does_not_guess_company_links(self):
        original={'shown_jobs':{'old':{'title':'Engineer','company':'Acme','link':'https://indeed.com/viewjob?jk=abc'}},'applied_emails':{'hr@acme.test':{'role':'Other role','company':'Acme'}}}
        before=copy.deepcopy(original); migrated=convert(original)
        self.assertEqual(original,before)
        self.assertIn('indeed:abc',migrated['shown_jobs'])
        self.assertTrue(next(iter(migrated['applications'].values()))['needs_review'])

    def test_track_summary_counts_only_selected_jobs(self):
        data=self.repo.load()
        data['shown_jobs']={'a':{'id':'a','title':'Engineer','company':'Acme','track':'engineering'},'b':{'id':'b','title':'Labeler','company':'Acme','track':'annotation'}}
        self.assertEqual(consolidated(data,'annotation')['summary']['total_jobs'],1)

    def test_ats_empty_and_zero_coverage_are_not_invented(self):
        from dashboard_server import analyze_ats_fit
        self.assertIsNone(analyze_ats_fit('',{})['score'])
        self.assertEqual(analyze_ats_fit('Python',{'summary':'No relevant experience'})['score'],0)

    def test_model_output_requires_known_id_score_and_real_evidence(self):
        import json
        from job_matching import validated_matches
        jobs=[{'title':'Engineer','company':'Acme','direct_link':'https://indeed.com/viewjob?jk=abc','description_snippet':'Python pipelines are required'}]
        good={'id':'indeed:abc','score':95,'evidence':[{'resume_quote':'Python pipelines','job_quote':'Python pipelines'}]}
        self.assertEqual(len(validated_matches(json.dumps([good]),jobs,'Built Python pipelines')),1)
        for changes in ({'id':'invented'},{'score':None},{'score':101},{'score':True},{'evidence':[{'resume_quote':'Invented skill','job_quote':'Python pipelines'}]}):
            self.assertEqual(validated_matches(json.dumps([{**good,**changes}]),jobs,'Built Python pipelines'),[])

    def test_ai_failure_creates_source_backed_manual_review_cards(self):
        from job_matching import match_jobs
        job={'title':'Data Annotator','company':'Acme','direct_link':'https://indeed.com/viewjob?jk=manual',
             'description_snippet':'Review image labels','source':'Indeed','track':'annotation'}
        def unavailable(_prompt):
            raise RuntimeError('models unavailable')
        digest=match_jobs([job],'Python and image processing',unavailable,'annotation')
        self.assertIn('MANUAL REVIEW',digest)
        self.assertIn('Data Annotator',digest)
        self.assertIn(job['direct_link'].replace('&','&amp;'),digest)
        self.assertNotIn('% MATCH',digest)

    def test_nvidia_model_is_configurable(self):
        import hunter
        response=type('Response',(),{'status_code':200,'json':lambda self:{'choices':[{'message':{'content':'[]'}}]}})()
        with patch.object(hunter,'NVIDIA_API_KEY','fake'), patch.object(hunter.requests,'post',return_value=response) as post:
            self.assertEqual(hunter.generate_with_nvidia('prompt','nvidia/test-model'),'[]')
        self.assertEqual(post.call_args.kwargs['json']['model'],'nvidia/test-model')

    def test_missing_attachment_never_sends(self):
        import email_sender
        with patch.object(email_sender,'GMAIL_APP_PASSWORD','fake'), patch.object(email_sender.smtplib,'SMTP') as smtp:
            ok,_=email_sender.send_application_email('hr@company.test','Engineer','Acme','Hello',resume_path=str(Path(self.temp.name)/'missing.pdf'))
            self.assertFalse(ok)
            smtp.assert_not_called()

    def test_application_email_uses_current_profile_and_resume(self):
        import email_sender
        with patch.object(email_sender, 'GMAIL_APP_PASSWORD', 'fake'), patch.object(email_sender.smtplib, 'SMTP') as smtp:
            smtp.return_value.send_message.return_value = None
            ok, _ = email_sender.send_application_email('hr@company.test', 'AI Engineer', 'Acme', 'unused')
            self.assertTrue(ok)
        message = smtp.return_value.send_message.call_args.args[0]
        html_body = next(part.get_payload(decode=True).decode(part.get_content_charset() or 'utf-8')
                         for part in message.walk() if part.get_content_type() == 'text/html')
        self.assertIn("2025 B.Tech graduate in AI &amp; Data Science", html_body)
        self.assertIn("currently working as a GeoAI Engineer at Geosavvy Private Limited", html_body)
        self.assertIn("AI Job Hunter", html_body)
        self.assertIn("ATS Resume Studio", html_body)
        attachment = next(part for part in message.walk() if part.get_filename())
        self.assertEqual(attachment.get_filename(), 'Stephen Paul R - AI Engineer Resume.pdf')
        self.assertGreater(len(attachment.get_payload(decode=True)), 100_000)

    def test_resume_suggestions_do_not_insert_unverified_skills(self):
        from dashboard_server import suggest_tailored_paragraph
        result=suggest_tailored_paragraph('summary','Built Python pipelines',['Docker'])
        self.assertEqual(result['suggested_text'],'Built Python pipelines')
        self.assertEqual(result['requires_evidence'],['Docker'])

    def test_card_delivery_persists_only_confirmed_success(self):
        import hunter
        from job_matching import match_jobs
        import json
        job={'title':'Machine Learning Engineer','company':'Acme','direct_link':'https://indeed.com/viewjob?jk=abc','description_snippet':'Python pipelines required','source':'Indeed','track':'engineering'}
        digest=match_jobs([job],'Built Python pipelines',lambda prompt:json.dumps([{'id':'indeed:abc','score':95,'evidence':[{'resume_quote':'Python pipelines','job_quote':'Python pipelines'}]}]),'engineering')
        with patch.object(hunter.requests,'post') as post, patch.object(hunter.time,'sleep'):
            post.return_value.json.return_value={'ok':False}
            post.return_value.status_code=200
            self.assertEqual(hunter.send_telegram_alert(digest,jobs=[job],bot_token='fake'),0)
            self.assertFalse(self.repo.load()['shown_jobs'])
            post.return_value.json.return_value={'ok':True}
            self.assertEqual(hunter.send_telegram_alert(digest,jobs=[job],bot_token='fake'),1)
            self.assertIn('indeed:abc',self.repo.load()['shown_jobs'])

    def test_manual_review_card_delivers_without_email(self):
        import hunter
        from job_matching import manual_review_cards
        job={'title':'Data Annotator','company':'Acme','direct_link':'https://indeed.com/viewjob?jk=manual',
             'description_snippet':'Review image labels','source':'Indeed','track':'annotation',
             'recruiter_email':'hr@company.test'}
        digest=manual_review_cards([job],'annotation')
        with patch.object(hunter.requests,'post') as post, patch.object(hunter.time,'sleep'), patch('application_service.send_once') as send:
            post.return_value.json.return_value={'ok':True}
            post.return_value.status_code=200
            self.assertEqual(hunter.send_telegram_alert(digest,jobs=[job],bot_token='fake',track='annotation'),1)
            send.assert_not_called()
            card_payloads = [call.kwargs['json'] for call in post.call_args_list if call.kwargs['json'].get('reply_markup')]
            buttons = [button['text'] for row in card_payloads[0]['reply_markup']['inline_keyboard'] for button in row]
            self.assertIn('📧 Approve & Send Cold Email', buttons)
        stored=self.repo.load()['shown_jobs']['indeed:manual']
        self.assertEqual(stored['title'],'Data Annotator')

    def test_card_without_recruiter_email_has_no_email_button(self):
        import hunter
        from job_matching import manual_review_cards
        job={'title':'Data Annotator','company':'Acme','direct_link':'https://indeed.com/viewjob?jk=no-email',
             'description_snippet':'Review image labels','source':'Indeed','track':'annotation'}
        digest=manual_review_cards([job],'annotation')
        with patch.object(hunter.requests,'post') as post, patch.object(hunter.time,'sleep'):
            post.return_value.json.return_value={'ok':True}
            post.return_value.status_code=200
            self.assertEqual(hunter.send_telegram_alert(digest,jobs=[job],bot_token='fake',track='annotation'),1)
            card_payloads = [call.kwargs['json'] for call in post.call_args_list if call.kwargs['json'].get('reply_markup')]
            buttons = [button['text'] for row in card_payloads[0]['reply_markup']['inline_keyboard'] for button in row]
            self.assertNotIn('📧 Approve & Send Cold Email', buttons)

    def test_cli_exit_code_reflects_delivery(self):
        import hunter
        with patch.object(hunter,'run_hunt',return_value=True), patch.object(hunter.sys,'argv',['hunter.py']):
            self.assertEqual(hunter.main(),0)
        with patch.object(hunter,'run_hunt',return_value=False), patch.object(hunter.sys,'argv',['hunter.py']):
            self.assertEqual(hunter.main(),1)


if __name__=='__main__':
    unittest.main()
