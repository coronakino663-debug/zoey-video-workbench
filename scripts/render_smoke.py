"""Explicit authorized technical test; never marks an item production-approved."""
import json
import sys
import traceback
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from pipeline.render import render


def main():
    cards=json.loads((ROOT/'data'/'cards.json').read_text())
    for card in cards:
        out=ROOT/'outputs'/card['id'];out.mkdir(parents=True,exist_ok=True)
        try:
            result=render(card['id'],{'title':card['title'],'words':card['words'],'review_status':'not_user_approved'})
            (out/'result.json').write_text(json.dumps(result,ensure_ascii=False,indent=2))
            print(card['id'],result,flush=True)
        except Exception:
            (out/'error.txt').write_text(traceback.format_exc())
            print(card['id'],'FAILED',traceback.format_exc(),flush=True)


if __name__=='__main__':main()
