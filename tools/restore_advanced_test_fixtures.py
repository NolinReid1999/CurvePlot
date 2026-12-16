"""Restore omitted synthetic S79 CSVs from the supplied original example XLSX.

The legacy source contains this synthetic workbook; the Windows handoff omitted
the example directory. Original CSVs are reused when present, other CSVs retain
the workbook's data. Their independent hashes/provenance are recorded, while
the original metadata and expected analytic cases are preserved unchanged.
"""
import argparse
import hashlib
import json
from pathlib import Path
import shutil

import numpy as np
import pandas as pd


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('legacy_folder',type=Path)
    args=p.parse_args()
    root=Path(__file__).resolve().parents[1]
    output=root/'output/s79-advanced-examples';output.mkdir(parents=True,exist_ok=True)
    manifests=list(args.legacy_folder.glob('*.json'));books=list(args.legacy_folder.glob('*.xlsx'))
    assert len(manifests)==len(books)==1
    catalog=json.loads(manifests[0].read_text(encoding='utf-8'))
    assert catalog['simulation'] is True and catalog['experimentalObservations'] is False
    shutil.copy2(manifests[0],output/'数据说明.json')
    shutil.copy2(books[0],output/'高级绘图示例数据.xlsx')
    receipts=[]
    for case in catalog['cases']:
        frame=pd.read_excel(books[0],sheet_name=case['sheet'])
        assert frame.shape==(case['rows'],len(case['headers']))
        assert list(frame.columns)==case['headers']
        originals=list(args.legacy_folder.glob(case['id'][:3]+'*.csv'))
        path=output/case['csv']
        if originals:
            assert len(originals)==1
            shutil.copy2(originals[0],path)
            for i in range(frame.shape[1]):
                actual=pd.read_csv(path).iloc[:,i]
                if frame.iloc[:,i].dtype.kind in 'biuf':
                    np.testing.assert_allclose(actual,frame.iloc[:,i],rtol=1e-14,atol=1e-14)
                else:assert actual.tolist()==frame.iloc[:,i].tolist()
            method='original-csv'
        else:
            frame.to_csv(path,index=False,lineterminator='\n')
            method='original-synthetic-workbook'
        sha=hashlib.sha256(path.read_bytes()).hexdigest()
        receipts.append({'case':case['id'],'method':method,'sha256':sha,
                         'original_csv_sha256':case['sha256'],'byte_identical':sha==case['sha256'],
                         'rows':len(frame),'columns':list(frame.columns)})
    (output/'windows-fixture-provenance.json').write_text(json.dumps({
        'synthetic_only':True,'source_workbook_sha256':hashlib.sha256(books[0].read_bytes()).hexdigest(),
        'cases':receipts},ensure_ascii=False,indent=2),encoding='utf-8')
    print(json.dumps(receipts,ensure_ascii=False,indent=2))


if __name__=='__main__':main()
