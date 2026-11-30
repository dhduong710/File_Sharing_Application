"""Interactive M1 client. Credentials are prompted and never logged/stored."""
import argparse
import getpass
import json
import shlex

from .connection import FspConnection
from .errors import FspError, TransportError


def main():
    parser=argparse.ArgumentParser(description='FSP M1 navigation client')
    parser.add_argument('--host',default='127.0.0.1')
    parser.add_argument('--port',type=int,default=9090)
    options=parser.parse_args()
    conn=FspConnection()
    print('Commands: ping, register USER, login USER, mkdir PATH, ls [PATH], cd PATH, pwd, stat PATH, logout, quit')
    try:
        while True:
            try:
                words=shlex.split(input('fsp> '))
                if not words: continue
                cmd=words[0].lower()
                if cmd in ('quit','exit'): break
                if cmd in ('register','login') and len(words)==2:
                    op,args=cmd.upper(),{'username':words[1],'password':getpass.getpass('Password: ')}
                elif cmd in ('ping','pwd','logout') and len(words)==1: op,args=cmd.upper(),{}
                elif cmd=='ls' and len(words)<=2: op,args='LIST',{'path':words[1] if len(words)==2 else '.'}
                elif cmd in ('mkdir','cd','stat') and len(words)==2: op,args=cmd.upper(),{'path':words[1]}
                else:
                    print('Invalid command or argument count'); continue
                if not conn.connected: conn.connect(options.host,options.port)
                if op=='LIST':
                    cursor=0
                    while cursor is not None:
                        result=conn.request(op,{**args,'cursor':cursor})
                        for entry in result['entries']: print(json.dumps(entry,ensure_ascii=False))
                        cursor=result['next_cursor']
                else: print(json.dumps(conn.request(op,args),ensure_ascii=False,indent=2))
            except FspError as exc: print(f'{exc.code}: {exc.message}')
            except TransportError as exc: print(f'Disconnected: {exc}. Login again on a new connection.')
            except ValueError as exc: print(f'Invalid input: {exc}')
            finally:
                # Do not retain plaintext credentials between terminal commands.
                if 'args' in locals() and 'password' in args: args.clear()
    except (EOFError,KeyboardInterrupt):
        print()
    finally:
        conn.close()


if __name__=='__main__': main()
