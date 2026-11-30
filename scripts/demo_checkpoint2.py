"""Volume I §7 live workflow: real framing, two users, recovery and all features."""
import argparse
import json
from .demo_m2 import run


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--host',default='127.0.0.1')
    parser.add_argument('--port',type=int,default=9090)
    parser.add_argument('--size-mib',type=int,default=100)
    args=parser.parse_args()
    if not 1<=args.port<=65535: parser.error('port must be 1–65535')
    if not 1<=args.size_mib<=2048: parser.error('size-mib must be 1–2048')
    print(json.dumps(run(args.host,args.port,args.size_mib,checkpoint=True),indent=2))


if __name__=='__main__': main()
