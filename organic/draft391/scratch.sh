# scratch.sh: a draft bot from random drafts, nothing from people (DSET=mh3). work files /tmp/w; then both.py scratch
cd /home/user/private-repo/organic/draft391; export SCRATCH=1; bash play.sh ${DSET}_t0; . /tmp/w/env.sh; unset OMP_NUM_THREADS; export TH=4
python3 rounds.py fit 1; for k in 1 2 3; do bash round.sh $k 80000 420; done
python3 -u -W ignore rounds.py learn 4 420 > /tmp/w/${DSET}_l4.log 2>&1; echo CHAINDONE
python3 -W ignore scratch_test.py make && bash play.sh ${DSET}_st && python3 -W ignore scratch_test.py read; echo TESTDONE
