import sys, time
sys.path.insert(0,'/home/radxa/md-rezero')
from md_rezero_0x0b import Tty, query, signed_mag, REG_POS, write_u8, write_bytes

t=Tty('/dev/ttyS2')
def pos(pid):
    q=query(t,pid,REG_POS,2)
    return signed_mag(q[0],q[1]) if q else None

targets={24:1753, 31:1820, 30:1820, 14:2343}
# 全部开扭矩
for pid in targets: write_u8(t,pid,40,1)
print('start', {p:pos(p) for p in targets})

# 模拟 daemon 50Hz：每 20ms 对 4 颗各写一次固定 goal（speed=100）
t0=time.time()
tick=0
while time.time()-t0 < 4.0:
    for pid,target in targets.items():
        write_bytes(t,pid,42,[target&0xff,(target>>8)&0xff,100,0,0,0])
    tick+=1
    if tick%25==0:
        print(' tick=%d t=%.1f %s' % (tick,time.time()-t0,{p:pos(p) for p in targets}))
    time.sleep(0.02)

print('final', {p:pos(p) for p in targets})
for pid in targets: write_u8(t,pid,40,0)
t.close()
