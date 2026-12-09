"""Export a consistent snapshot without logging credentials or private records."""
import json
from datetime import datetime
from pathlib import Path
from dotenv import load_dotenv
from storage import load_history


def main():
    load_dotenv()
    target=Path(__file__).with_name('history-backup-' + datetime.now().strftime('%Y%m%d-%H%M%S') + '.json')
    snapshot=load_history()
    with target.open('x',encoding='utf-8') as output:
        json.dump(snapshot,output,ensure_ascii=False,indent=2)
    print(f'Private snapshot saved: {target.name}')


if __name__=='__main__':
    main()
