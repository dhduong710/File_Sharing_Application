"""Run the real M1 workflow against a running localhost FSP server."""
import argparse
import secrets

from client.connection import FspConnection
from client.errors import FspError


def main():
    parser=argparse.ArgumentParser(description='M1 real-server demonstration (creates two demo accounts)')
    parser.add_argument('--host',default='127.0.0.1')
    parser.add_argument('--port',type=int,default=9090)
    options=parser.parse_args()
    suffix=secrets.token_hex(4)
    users=['alice_'+suffix,'bob_'+suffix]
    password=secrets.token_urlsafe(24)
    clients=[FspConnection() for _ in range(3)]
    try:
        for conn in clients: conn.connect(options.host,options.port)
        alice,bob,duplicate=clients
        assert alice.request('PING',{})=={}
        print('PASS PING')
        for conn,user in zip(clients,users):
            credentials={'username':user,'password':password}
            conn.request('REGISTER',credentials)
            session=conn.request('LOGIN',credentials)
            assert session['cwd']=='/'
        print('PASS REGISTER/LOGIN: two independent accounts')
        try: duplicate.request('LOGIN',{'username':users[0],'password':password})
        except FspError as exc:
            assert exc.code=='ALREADY_LOGGED_IN'
        else: raise AssertionError('Duplicate login incorrectly accepted')
        print('PASS duplicate login rejected')
        alice.request('MKDIR',{'path':'/docs'})
        assert 'docs' in [e['name'] for e in alice.request('LIST',{'path':'/'})['entries']]
        assert 'docs' not in [e['name'] for e in bob.request('LIST',{'path':'/'})['entries']]
        alice.request('CD',{'path':'/docs'})
        assert alice.request('PWD',{})['cwd']=='/docs'
        assert bob.request('PWD',{})['cwd']=='/'
        print('PASS MKDIR/LIST/CD/PWD: isolated roots and CWD')
        alice.request('LOGOUT',{})
        duplicate.request('LOGIN',{'username':users[0],'password':password})
        duplicate.request('LOGOUT',{}); bob.request('LOGOUT',{})
        print('PASS LOGOUT: claim released and login works again')
        print('M1 DEMO PASS')
    finally:
        for conn in clients: conn.close()


if __name__=='__main__': main()
