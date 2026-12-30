"""Explicit maintenance entry point; never called by normal app startup or setup."""
import argparse
from pathlib import Path
import re
import sys

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from kk import db


def main():
    parser=argparse.ArgumentParser(description='Clear confirmed sample orders after a verified SQL backup.')
    parser.add_argument('--execute',action='store_true',help='Execute reset; otherwise show counts only.')
    args=parser.parse_args()
    if db.database_name()!='VR_Kappi_Katte':
        raise ValueError('This runner must use the cafe production database VR_Kappi_Katte.')
    source=(ROOT/'outputs/maintenance/RESET-SAMPLE-ORDERS.sql').read_text(encoding='utf-8')
    if args.execute:source=source.replace('DECLARE @ExecuteReset bit = 0;','DECLARE @ExecuteReset bit = 1;')
    c=db.open_connection(autocommit=True)
    c.timeout=300
    try:
        for batch in re.split(r'^\s*GO\s*$',source,flags=re.MULTILINE|re.I):
            if not batch.strip():continue
            cursor=c.cursor()
            try:
                cursor.execute(batch)
                while True:
                    if cursor.description:
                        names=[d[0] for d in cursor.description]
                        for row in cursor.fetchall():
                            print(' | '.join(f'{name}: {value}' for name,value in zip(names,row)),flush=True)
                    if not cursor.nextset():break
            finally:cursor.close()
    finally:c.close()


if __name__=='__main__':
    try:main()
    except Exception as exc:
        print('Reset failed: '+str(exc),file=sys.stderr)
        print('The cafe was not restarted. Read the error and verify the database before restarting.',file=sys.stderr)
        raise SystemExit(1)
