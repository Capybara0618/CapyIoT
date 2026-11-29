"""Bounded Redis outage rehearsal, only in a named offline verification stack."""
import argparse
import json
import ssl
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import Request, urlopen
from microservices_common import Target, containers, run, write_json
from microservices_control import service


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--project',required=True)
    p.add_argument('--env-file',type=Path,required=True)
    p.add_argument('--report-dir',type=Path,required=True)
    a=p.parse_args()
    target=Target(a.project,Path('compose.microservices.yml'),a.env_file,verification=True)
    target.preflight()
    if target.manifest['modelMode']!='offline': raise ValueError('Offline verification only')
    folder=a.report_dir.resolve()
    if folder.exists() or not folder.is_relative_to(Path('var').resolve()): raise ValueError('New private report path required')
    folder.mkdir(parents=True)
    redis=service(containers(a.project),'redis')['id']
    ctx=ssl.create_default_context(cafile=target.bundle/'pki/edge/ca.pem')
    base='https://localhost:'+target.values['MS_HTTPS_PORT']+'/api/v1'
    token=None
    def call(path,body=None):
        headers={'Content-Type':'application/json'}
        if token: headers['Authorization']='Bearer '+token
        request=Request(base+path,data=json.dumps(body).encode() if body is not None else None,headers=headers)
        try:
            with urlopen(request,context=ctx,timeout=10) as response: return response.status,json.load(response)
        except HTTPError as error: return error.code,json.load(error)
    password=(target.bundle/'secrets/demo-admin-password').read_text(encoding='utf8').strip()
    status,login=call('/auth/login',{'loginName':'supervisor','password':password})
    assert status==200
    token=login['data']['accessToken']
    devices=json.loads((target.bundle/'video-devices.json').read_text(encoding='utf8'))
    device=devices[0]
    simulator=a.project+'-redis-rehearsal'
    stopped=False
    simulator_started=False
    proof={'status':'FAILED','startedAt':datetime.now(timezone.utc).isoformat(),'project':a.project}
    try:
        run(target.compose('--profile','public','--profile','ingress','--profile','simulation','run','-d','--name',simulator,'simulator','--scenario','steady','--interval-ms','1000',active=True,offline=True))
        simulator_started=True
        path='/devices/'+device['deviceId']
        deadline=time.monotonic()+45
        while True:
            status,before=call(path)
            heartbeat=before.get('data',{}).get('lastHeartbeatReceivedAt')
            if status==200 and heartbeat and datetime.fromisoformat(heartbeat.replace('Z','+00:00'))>datetime.fromisoformat(proof['startedAt']): break
            if time.monotonic()>deadline: raise AssertionError('MQTT input did not become current')
            time.sleep(.5)
        run(['docker','stop','--time','5',redis]);stopped=True
        status,summary=call('/devices/summary')
        assert status==200 and isinstance(summary['data']['total'],int)
        proof['readDuringOutage']={'status':status,'total':summary['data']['total']}
        status,blocked=call('/device-sessions',{'deviceId':device['deviceId'],'secret':device['deviceSecret'],'sessionId':str(uuid.uuid4())})
        assert status==503 and blocked['code']=='DEVICE_AUTH_LIMIT_UNAVAILABLE'
        proof['newSessionDuringOutage']={'status':status,'code':blocked['code']}
        deadline=time.monotonic()+15
        while True:
            status,after=call(path)
            later=after.get('data',{}).get('lastHeartbeatReceivedAt')
            if status==200 and later and later>heartbeat: break
            if time.monotonic()>deadline: raise AssertionError('Existing MQTT delivery stalled')
            time.sleep(.5)
        proof['existingMqttContinued']={'before':heartbeat,'after':later}
        proof['status']='PASSED'
    finally:
        if stopped: run(['docker','start',redis])
        if simulator_started: run(['docker','stop','--time','5',simulator])
        call('/auth/logout',{})
        proof['finishedAt']=datetime.now(timezone.utc).isoformat()
        write_json(folder/'redis-outage.json',proof)
    print('Redis outage rehearsal passed; cache read fallback, new-session fail-closed and ongoing MQTT delivery verified')


if __name__=='__main__': main()
