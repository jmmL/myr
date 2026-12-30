# round.sh K GAMES SECS: learn (if no net yet), draft, play, refit, dev test
. /tmp/w/env.sh; unset OMP_NUM_THREADS; export TH=4; cd /home/user/private-repo/organic/draft391; K=$1; S=${DSET:-fdn}
[ -e /tmp/w/${S}_net$K.pt ] || python3 -u -W ignore rounds.py learn $K $3 > /tmp/w/${S}_l$K.log 2>&1
python3 -W ignore rounds.py draft $K 700 $2 && bash play.sh ${S}_r$K && python3 rounds.py fit $((K+1)) && echo ROUNDDONE $K
