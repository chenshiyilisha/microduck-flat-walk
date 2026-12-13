#!/usr/bin/env python3
# -*- coding: utf-8 -*-
import json
p='/etc/robot/feetech-ft5/robotd.toml'
lines=open(p,encoding='utf-8').read().splitlines()
print(json.dumps({'kind':'FEETECH_CFG_HEAD_BOARD','lines':list(enumerate(lines[:70],1))},ensure_ascii=False))
