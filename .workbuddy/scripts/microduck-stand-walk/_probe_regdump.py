import sys
sys.path.insert(0,'/home/radxa/md-rezero')
from md_rezero_0x0b import Tty, query, IDS

# 关键寄存器（按 fanhao feetech.py REGISTERS 正确映射）
REGS=[(5,1,'ID'),(6,1,'baud'),(8,1,'ack'),(9,2,'minAngle'),(11,2,'maxAngle'),
      (13,1,'maxTemp'),(14,1,'maxV'),(15,1,'minV'),(16,2,'maxTorque'),
      (19,1,'unloadCond'),(21,1,'PosP'),(22,1,'PosD'),(23,1,'PosI'),
      (24,1,'minStartTorque'),(26,1,'deadband+'),(27,1,'deadband-'),
      (28,2,'protectCurrent'),(30,1,'resolution'),(31,2,'offset'),
      (33,1,'MODE'),(34,1,'holdTorque'),(36,2,'overloadTorque'),
      (40,1,'torque'),(41,1,'accel'),(42,2,'goal'),(46,2,'speed'),
      (48,2,'torqueLimit'),(55,1,'lock'),(56,2,'pos'),(60,2,'load'),
      (62,1,'volts'),(63,1,'temp'),(65,1,'status'),(66,1,'moving'),(67,2,'goalReadback')]

t=Tty('/dev/ttyS2')
for pid in (20,31,24):
    print('\n=== servo %d ===' % pid)
    for addr,n,name in REGS:
        q=query(t,pid,addr,n)
        print('  reg%-3d %-14s = %-8s%s' % (addr,name,q.hex() if q else 'None',
              '  <<<' if name in ('MODE','PosP','PosD','PosI','deadband+','deadband-','torque','lock') else ''))
t.close()
