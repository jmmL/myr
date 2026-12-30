#!/bin/bash
# go.sh PLAYER SEED SEC DEALS OUT
cd /home/user/w
export ORGANIC_GONET=vec ORGANIC_AVX512=1 OPENBLAS_NUM_THREADS=1 GOMAXPROCS=1
export R_CFG=mh3.json R_PLAYER=$1 R_SEED=$2 R_SEC=$3 R_DEALS=$4 R_OUT=$5
exec ./l388.bin -test.run 'TestLand388$' -test.timeout 0 -test.v   # go test -tags openblas -c -o l388.bin ./organic, engine bd81ed9d4d + 381-replay17, 382-play-on, 388-landscapes patches
