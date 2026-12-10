"""Check only the commissioned coordinate leader / fixed dimension pairs on one saved sheet."""
import argparse
import json
from pathlib import Path
import re
import sys
from plan_native_leaders import saved_coordinate_pairs


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("scope",type=Path)
    parser.add_argument("readback",type=Path)
    args=parser.parse_args()
    try:
        scope=json.loads(args.scope.read_bytes())
        observed=json.loads(args.readback.read_bytes())
        sha=scope["drawing_sha256"]
        if not isinstance(sha,str) or not re.fullmatch("[0-9a-fA-F]{64}",sha):
            raise ValueError("缺保存版本")
        result=saved_coordinate_pairs(scope["coordinate_leader_pairs"],observed,scope["code"],sha)
    except (KeyError,ValueError,TypeError,OSError) as exc:
        result={"status":"LOCAL_EVIDENCE_NEEDED","error":str(exc)}
    print(json.dumps(result,ensure_ascii=False,indent=2))
    return 0 if result["status"]=="MATCH" else 2


if __name__=="__main__":
    sys.exit(main())
