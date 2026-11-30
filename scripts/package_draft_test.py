"""Prepare a new self-contained draft; optional installation never overwrites drafts."""
import argparse
import json
import shutil
import uuid
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('card')
    parser.add_argument('--install-root',type=Path)
    args=parser.parse_args()
    out=ROOT/'outputs'/args.card
    name='workbench-bundle-'+args.card
    bundle=out/'draft-bundle'
    if bundle.exists():raise FileExistsError('Bundle already exists; preserve previous experiment')
    assets=bundle/'assets';assets.mkdir(parents=True)
    final=(args.install_root/name) if args.install_root else bundle
    replacements={}
    for file in [*sorted(out.glob('part-*.mp4')),out/'voice.wav',out/'accent.wav',out/'cover.jpg']:
        shutil.copy2(file,assets/file.name)
        replacements[str(file)]=str(final/'assets'/file.name)
    def replace(value):
        if isinstance(value,dict):return {k:replace(v) for k,v in value.items()}
        if isinstance(value,list):return [replace(v) for v in value]
        if isinstance(value,str):return replacements.get(value,value)
        return value
    content=replace(json.loads((out/'draft'/'draft_info.json').read_text()))
    (bundle/'draft_info.json').write_text(json.dumps(content,ensure_ascii=False))
    meta=replace(json.loads((out/'draft'/'draft_meta_info.json').read_text()))
    meta.update(draft_id=str(uuid.uuid4()).upper(),draft_name=name,draft_fold_path=str(final),draft_root_path=str(final.parent))
    (bundle/'draft_meta_info.json').write_text(json.dumps(meta,ensure_ascii=False))
    if args.install_root:
        shutil.copytree(bundle,final) # refuses an existing destination
    print(str(final))


if __name__=='__main__':main()
