"""底层飞特协议 0x08 REBOOT 全部舵机——绕过 daemon native backend 的"不支持 reboot"限制。

背景：robotctl robot reboot-motors 返回 accepted:true 但 daemon 日志报
"HD1910 reboot is not supported by this native backend"（假绿）。
而 fanhao tools/servo-web/feetech.py 实证 REBOOT=0x08，无应答，约 800ms 回来。

用法：--apply（真发 reboot） / --dry-run
安全：只发协议 REBOOT 指令，不改任何寄存器/零位/标定；reboot 后扭矩全关。
"""
import argparse, json, struct, sys, time
sys.path.insert(0,'/home/radxa/md-rezero')
from md_rezero_0x0b import IDS, Tty, frame, query, signed_mag, REG_POS, REG_TORQUE, write_u8

REBOOT = 0x08
PING = 0x01

def reboot_servos(t, ids, wait=True):
    """发底层 REBOOT，并用重启后的 REG_POS 回读确认确实回来了。

    2026-12-03：旧版 --apply 恒 return 0，没有任何成功判据，正好重演它要绕开的
    `accepted:true` 假绿。现在区分 sent 与 confirmed，回读全 None 即 UNCONFIRMED。
    """
    before = {pid: (signed_mag(*query(t, pid, REG_POS, 2))
                    if query(t, pid, REG_POS, 2) else None) for pid in ids}
    for pid in ids:
        write_u8(t, pid, REG_TORQUE, 0)
    sent = []
    for pid in ids:
        t.xfer(frame(pid, REBOOT), 0)   # 无应答
        sent.append(pid)
        if wait:
            time.sleep(0.1)
    if wait:
        print('WAIT 3s for servos to come back...', flush=True)
        time.sleep(3.0)
    after = {}
    for pid in ids:
        q = query(t, pid, REG_POS, 2)
        after[pid] = signed_mag(q[0], q[1]) if q else None
    ok = bool(after) and all(v is not None for v in after.values())
    return {"mode": "APPLIED", "sent": sent, "before": before, "after": after,
            "verdict": "REBOOT_CONFIRMED" if ok else "REBOOT_UNCONFIRMED",
            "note": "回读非 None 只证明舵机恢复应答，不等于零位/站立正确"}

def main():
    ap=argparse.ArgumentParser()
    g=ap.add_mutually_exclusive_group(required=True)
    g.add_argument('--apply',action='store_true')
    g.add_argument('--dry-run',action='store_true')
    g.add_argument('--selfcheck',action='store_true')
    ap.add_argument('--ids',default=','.join(str(i) for i in IDS))
    args=ap.parse_args()
    if args.selfcheck:
        checks=[]
        checks.append(('constants', REBOOT==0x08 and PING==0x01))
        checks.append(('frame_reboot', frame(20,REBOOT)==b'\xff\xff\x14\x02\x08\xe1'))
        checks.append(('ids_15', len(IDS)==15))
        class FakeTty:
            def __init__(self, dead=False):
                self.dead=dead
                self.reboots=[]
                self.torque_off=[]
            def xfer(self, tx, expect=0, timeout=0.06):
                if len(tx)<5 or tx[0]!=0xFF or tx[1]!=0xFF: return b''
                pid,ln,inst=tx[2],tx[3],tx[4]
                params=tx[5:5+max(0,ln-2)]
                if inst==REBOOT:
                    self.reboots.append(pid); return b''
                def pkt(data):
                    body=bytes([pid,len(data)+2,0])+data
                    return b'\xff\xff'+body+bytes([(~sum(body))&0xFF])
                if self.dead: return b''
                if inst==2:  # READ
                    addr=params[0] if params else 0
                    if addr==REG_POS: return pkt(struct.pack('<H',2048))
                    return pkt(bytes(params[1] if len(params)>1 else 1))
                if inst==3 and params:
                    if params[0]==REG_TORQUE: self.torque_off.append((pid,params[1]))
                    return pkt(b'')
                return pkt(b'')
        ft=FakeTty()
        rep=reboot_servos(ft, IDS, wait=False)
        checks.append(('apply_confirmed', rep['verdict']=='REBOOT_CONFIRMED' and
                       len(ft.reboots)==len(IDS)))
        checks.append(('torque_off_before_reboot', len(ft.torque_off)==len(IDS)))
        dead=FakeTty(dead=True)
        rep_bad=reboot_servos(dead, IDS, wait=False)
        checks.append(('neg_deadtty_unconfirmed', rep_bad['verdict']=='REBOOT_UNCONFIRMED'))
        passed=sum(1 for _,p in checks if p)
        print('SELFCHECK %d/%d' % (passed,len(checks)))
        for n,p in checks:
            if not p: print('  FAIL:',n)
        print('SELFCHECK', 'ALL_PASS' if passed==len(checks) else 'FAILED')
        return 0 if passed==len(checks) else 2
    ids=[int(x) for x in args.ids.split(',')]
    print('REBOOT ids=',ids,'mode=',('APPLY' if args.apply else 'DRY'))
    if args.dry_run:
        for pid in ids: print('  would reboot id=%d frame=%s' % (pid,frame(pid,REBOOT).hex()))
        return 0
    t=Tty('/dev/ttyS2')
    try:
        rep=reboot_servos(t, ids, wait=True)
    finally:
        t.close()
    print(json.dumps(rep, ensure_ascii=False, indent=2))
    return 0 if rep['verdict']=='REBOOT_CONFIRMED' else 3

if __name__=='__main__':
    sys.exit(main())
