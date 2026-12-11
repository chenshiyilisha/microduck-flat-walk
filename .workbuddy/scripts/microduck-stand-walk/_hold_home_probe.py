import json, socket, time, sys
SOCK='/run/robotd.sock'

def rpc(method, params=None, timeout=15):
    s=socket.socket(socket.AF_UNIX, socket.SOCK_STREAM); s.settimeout(timeout); s.connect(SOCK)
    f=s.makefile('rwb')
    req={'jsonrpc':'2.0','id':1,'method':method}
    if params is not None: req['params']=params
    f.write((json.dumps(req,separators=(',',':'))+'\n').encode()); f.flush()
    line=f.readline().decode('utf-8','replace')
    s.close()
    try: return json.loads(line)
    except Exception: return {'raw':line[:500]}

def gate(tag):
    r=rpc('robot.busStatus').get('result') or {}
    g=r.get('home_start_guard',{}); n=r.get('native',{})
    j={x['id']:x for x in n.get('joints',[])}
    h=n.get('hold')
    print('%s err=%.2f tilt=%.2f torque=%s homed=%s | 24=%-5s 30=%-5s 31=%-5s 14=%-5s | hold=%s' % (
        tag,g.get('max_joint_error_deg',-1),g.get('tilt_deg',-1),n.get('torque_enabled'),r.get('homed'),
        j.get(24,{}).get('position_raw'),j.get(30,{}).get('position_raw'),
        j.get(31,{}).get('position_raw'),j.get(14,{}).get('position_raw'),
        json.dumps(h,ensure_ascii=False)[:300]))
    return r

gate('BEFORE')
p={'action':'hold-home','directions':[-1]*15,'duration_ms':3000}
print('HOLD_HOME_REQ',json.dumps(p))
print('REPLY',json.dumps(rpc('robot.busCommand',p,timeout=25),ensure_ascii=False)[:600])
for i in range(6):
    gate('T%.1f'%(i*1.0))
    time.sleep(1.0)
