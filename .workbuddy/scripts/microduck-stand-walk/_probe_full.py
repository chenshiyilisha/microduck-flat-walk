import sys, time, struct
sys.path.insert(0,'/home/radxa/md-rezero')
from md_rezero_0x0b import Tty, query, signed_mag, REG_POS, write_u8, write_bytes

t=Tty('/dev/ttyS2')
pid=32  # head_yaw，最安全

def pos():
    q=query(t,pid,REG_POS,2)
    return signed_mag(q[0],q[1]) if q else None
def rd(a,n):
    q=query(t,pid,a,n)
    return q.hex() if q else None

def goal6(raw):
    lo,hi=struct.pack('<H',raw & 0xffff)
    return [lo,hi,0,0,0,0]

def attempt(label, target):
    print('\n--- %s target=%d ---' % (label,target))
    print(' before pos=%s tq=%s lock=%s goal=%s' % (pos(),rd(40,1),rd(55,1),rd(42,2)))
    # 扭矩开 + 解锁
    write_u8(t,pid,40,1)
    write_u8(t,pid,55,0)
    # 6 字节 goal
    write_bytes(t,pid,42,goal6(target))
    print(' written goal=%s tq=%s lock=%s' % (rd(42,2),rd(40,1),rd(55,1)))
    for i in range(6):
        time.sleep(0.5)
        print('  t=%.1f pos=%s load=%s' % ((i+1)*0.5,pos(),rd(51,1)))
    # 恢复
    cur=pos()
    if cur is not None:
        write_bytes(t,pid,42,goal6(cur))
    write_u8(t,pid,55,1)
    write_u8(t,pid,40,0)
    print(' restored pos=%s' % pos())

start=pos()
# 正对照：写偏离当前 400 counts 的目标
attempt('POSITIVE', start-400)
# 负对照：写等于当前的目标（本应不动，作为 scrub 检查）
attempt('NEGATIVE_same', pos())
t.close()
