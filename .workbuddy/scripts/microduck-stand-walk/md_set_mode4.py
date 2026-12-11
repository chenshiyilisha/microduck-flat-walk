"""把 15 颗 HD1910 舵机 reg33 设为 MODE=4（位置伺服模式）——根因修复。

背景：板上 reg33 MODE=0（力矩/手动模式），位置环未启用，goal 不被执行环
装载（reg67 goalReadback 恒=当前位置）。control48 源码诊断期望 mode=4。
_probe_mode.py 板上实证：MODE=4 时写 goal 后舵机瞬间跟随到位。

寄存器映射（fanhao tools/servo-web/feetech.py REGISTERS）：
  reg33 = 运行模式(EEPROM)，4=位置伺服；reg55 = 锁标志(SRAM)，写前必须 unlock=0
用法：--dry-run / --apply / --selfcheck
安全：只改 reg33（EEPROM 模式位），不改零位(reg31)/标定/ID/波特率。
"""
import argparse, sys, time
sys.path.insert(0,'/home/radxa/md-rezero')
from md_rezero_0x0b import IDS, Tty, query, frame, write_u8, status_byte

REG_MODE=33
REG_LOCK=55
MODE_POSITION=4

def apply_mode4(t, ids=IDS, delay=True):
    """逐颗 unlock -> 写 MODE=4 -> 回读确认 -> relock；全部确认才 True。"""
    ok = True
    for pid in ids:
        before = query(t,pid,REG_MODE,1)
        before = before[0] if before else None
        write_u8(t,pid,REG_LOCK,0)
        if delay: time.sleep(0.02)
        write_u8(t,pid,REG_MODE,MODE_POSITION)
        if delay: time.sleep(0.02)
        q = query(t,pid,REG_MODE,1)
        m = q[0] if q else None
        write_u8(t,pid,REG_LOCK,1)
        print('  id=%-3d MODE %s -> %s %s' % (pid,before,m,'OK' if m==MODE_POSITION else 'FAIL'))
        ok = ok and (m == MODE_POSITION)
    return ok

def main():
    ap=argparse.ArgumentParser()
    g=ap.add_mutually_exclusive_group(required=True)
    g.add_argument('--apply',action='store_true')
    g.add_argument('--dry-run',action='store_true')
    g.add_argument('--selfcheck',action='store_true')
    # 2026-12-03：旧版 --verify-only 不在互斥组，--apply --verify-only 会静默不写却
    # 仍打印 AFTER/VERDICT；现在必须显式选一种动作。
    g.add_argument('--verify-only',action='store_true')
    args=ap.parse_args()
    if args.selfcheck:
        checks=[]
        checks.append(('constants', REG_MODE==33 and MODE_POSITION==4 and REG_LOCK==55))
        checks.append(('ids_15', len(IDS)==15))
        f=frame(31,3,bytes([33,4]))
        checks.append(('frame_write_mode4', f==b'\xff\xff\x1f\x04\x03\x21\x04\xb4'))
        checks.append(('frame_ping', frame(99,0x01)[2]==99))

        # 🔴 2026-12-03：写 PATH 真跑负对照。旧自检只验常量，写 4 后回读 0 仍会被
        # 主流程判 FAIL，但没有任何测试证明这一点。
        class FakeTty:
            def __init__(self, stuck=False):
                self.stuck=stuck
                self.modes={pid:0 for pid in IDS}
                self.writes=[]
            def xfer(self, tx, expect=6, timeout=0.06):
                if len(tx)<5 or tx[0]!=0xFF or tx[1]!=0xFF: return b''
                pid,ln,inst=tx[2],tx[3],tx[4]
                params=tx[5:5+max(0,ln-2)]
                def pkt(data):
                    body=bytes([pid,len(data)+2,0])+data
                    return b'\xff\xff'+body+bytes([(~sum(body))&0xFF])
                if inst==2:  # READ
                    addr=params[0] if params else 0
                    if addr==REG_MODE: return pkt(bytes([self.modes.get(pid,0)]))
                    if addr==REG_LOCK: return pkt(b'\x01')
                    return pkt(bytes(params[1] if len(params)>1 else 1))
                if inst==3 and params:  # WRITE
                    self.writes.append((pid,params[0],params[1:]))
                    if params[0]==REG_MODE and not self.stuck:
                        self.modes[pid]=params[1]
                    return pkt(b'')
                return pkt(b'')
        ft=FakeTty()
        ok=apply_mode4(ft, delay=False)
        checks.append(('apply_all_mode4', ok and all(ft.writes)))
        checks.append(('apply_unlock_relock',
                       sum(1 for _,a,d in ft.writes if a==REG_LOCK and d==b'\x00')==len(IDS) and
                       sum(1 for _,a,d in ft.writes if a==REG_LOCK and d==b'\x01')==len(IDS)))
        stuck=FakeTty(stuck=True)
        checks.append(('neg_readback_zero_red', apply_mode4(stuck, delay=False) is False))
        passed=sum(1 for _,p in checks if p)
        print('SELFCHECK %d/%d' % (passed,len(checks)))
        for n,p in checks:
            if not p: print('  FAIL:',n)
        print('SELFCHECK', 'ALL_PASS' if passed==len(checks) else 'FAILED')
        return 0 if passed==len(checks) else 2

    t=Tty('/dev/ttyS2')
    def mode(pid):
        q=query(t,pid,REG_MODE,1); return q[0] if q else None
    def lock(pid):
        q=query(t,pid,REG_LOCK,1); return q[0] if q else None

    before={pid:mode(pid) for pid in IDS}
    print('BEFORE MODE:',before)
    if args.verify_only or args.dry_run:
        pass
    else:
        apply_mode4(t)
        time.sleep(0.5)
    after={pid:mode(pid) for pid in IDS}
    print('AFTER MODE:',after)
    ok=all(v==MODE_POSITION for v in after.values())
    print('VERDICT:', 'ALL_MODE4_OK' if ok else 'MODE4_INCOMPLETE')
    t.close()
    return 0 if ok else 2

if __name__=='__main__':
    sys.exit(main())
