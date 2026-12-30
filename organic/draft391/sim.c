/* 391: the deck judge, its deck builder and 390's drafter in C, for many decks at once. Mirrors draft/limited/pickbot/judge.go.
   Facts u (15 per card): nonland, land, creature, mana value, pips WUBRG, curve buckets. */
#include <math.h>
#include <string.h>
#include <stdlib.h>
#define NF 15
#define NS 22
#define MAXK 16
typedef struct { int n, K; const double *u, *v, *w, *e, *kw; const int *mask, *land, *lcol; } J;
static const int PA[10]={0,0,0,0,1,1,1,2,2,3}, PB[10]={1,2,3,4,2,3,4,3,4,4};
static double shape(const double *w,const double *s,double basics){
  double n=s[0]>1?s[0]:1,l=s[1]+basics,cre=s[2],mv=s[3]/n,hi=0,lo=0,tot=0,cols=0;
  for(int i=4;i<9;i++){double p=s[i];tot+=p;if(p>0)cols++;if(p>hi){lo=hi;hi=p;}else if(p>lo)lo=p;}
  if(tot<1)tot=1;
  double x=w[0]*fabs(l-17)+w[1]*fmax(0,16-l)+w[2]*fmax(0,l-17)+w[3]*cre/5+w[4]*(cre-15)/5*(cre-15)/5+w[5]*mv+w[6]*(mv-3)*(mv-3)+w[7]*(cols-2)+w[8]*5*(1-(hi+lo)/tot)+w[9]*5*lo/tot;
  for(int i=0;i<6;i++){double b=s[9+i]/3;x+=w[10+i]*b+w[16+i]*b*b;}
  return x;
}
static double quad(const J*j,const double*f){double x=0;for(int k=0;k<j->K;k++)x+=j->kw[k]*f[k]*f[k];return x;}
/* a land belongs in a deck of these colours: gives none (its text is what counts), any, only the deck's, or two of them */
static int fits(int l,int cols){return l==0||l==31||!(l&~cols)||__builtin_popcount(l&cols)>=2;}
typedef struct{int c;double v;}it;
static int cmp(const void*a,const void*b){double x=((const it*)a)->v,y=((const it*)b)->v;return x>y?-1:x<y?1:((const it*)a)->c-((const it*)b)->c;}
/* mask: bit q = castable in colour pair q (PA, PB). pool: np card numbers, <0 = none. on: 1 for each pool slot in the main deck. bas: basics. Returns the judge's score. */
static double build1(const J*j,const short*pool,int np,int lands,unsigned char*on_out,int*bas){
  it ps[64];int slot[64],m=0;memset(on_out,0,np);
  for(int i=0;i<np;i++){int c=pool[i];if(c<0||j->land[c])continue;ps[m].c=c*64+i;ps[m].v=j->v[c];m++;}
  qsort(ps,m,sizeof(it),cmp);
  for(int i=0;i<m;i++){slot[i]=ps[i].c&63;ps[i].c>>=6;}
  double st[10];int ord[10];
  for(int q=0;q<10;q++){int n=0;double x=0;for(int i=0;i<m&&n<23;i++)if((j->mask[ps[i].c]>>q&1)){n++;x+=ps[i].v;}st[q]=x-.15*(23-n);ord[q]=q;}
  for(int a=1;a<10;a++)for(int b=a;b>0&&st[ord[b]]>st[ord[b-1]];b--){int t=ord[b];ord[b]=ord[b-1];ord[b-1]=t;}
  double best=-1e300;unsigned char bon[64];double bs[NF];int K=j->K;
  for(int t=0;t<5;t++){
    int q=ord[t],n=0;unsigned char on[64]={0};double s[NF]={0},f[MAXK]={0},v=0;
    for(int p=0;p<2;p++)for(int i=0;i<m&&n<23;i++){int c=ps[i].c;if(on[i]||(j->mask[c]>>q&1)!=(p==0))continue;on[i]=1;n++;v+=ps[i].v;for(int k=0;k<NF;k++)s[k]+=j->u[c*NF+k];for(int k=0;k<K;k++)f[k]+=j->e[c*K+k];}
    double cur=v+shape(j->w,s,40-s[0]-s[1])+quad(j,f);
    for(int step=0;step<40;step++){
      double g=cur+1e-9;int gi=-1,go=-1;
      for(int i=-1;i<m;i++){
        if(i>=0?!on[i]:n>=24)continue;
        double s1[NF],f1[MAXK],v1=v;memcpy(s1,s,sizeof s);memcpy(f1,f,sizeof(double)*K);
        if(i>=0){int c=ps[i].c;for(int k=0;k<NF;k++)s1[k]-=j->u[c*NF+k];for(int k=0;k<K;k++)f1[k]-=j->e[c*K+k];v1-=ps[i].v;
          if(n>22){double x=v1+shape(j->w,s1,40-s1[0]-s1[1])+quad(j,f1);if(x>g){g=x;gi=i;go=-1;}}}
        for(int o=0;o<m;o++){if(on[o])continue;int c=ps[o].c;double s2[NF],f2[MAXK];for(int k=0;k<NF;k++)s2[k]=s1[k]+j->u[c*NF+k];for(int k=0;k<K;k++)f2[k]=f1[k]+j->e[c*K+k];
          double x=v1+ps[o].v+shape(j->w,s2,40-s2[0]-s2[1])+quad(j,f2);if(x>g){g=x;gi=i;go=o;}}
      }
      if(gi<0&&go<0)break;
      cur=g;
      if(gi>=0){int c=ps[gi].c;on[gi]=0;n--;v-=ps[gi].v;for(int k=0;k<NF;k++)s[k]-=j->u[c*NF+k];for(int k=0;k<K;k++)f[k]-=j->e[c*K+k];}
      if(go>=0){int c=ps[go].c;on[go]=1;n++;v+=ps[go].v;for(int k=0;k<NF;k++)s[k]+=j->u[c*NF+k];for(int k=0;k<K;k++)f[k]+=j->e[c*K+k];}
    }
    if(cur>best){best=cur;memcpy(bon,on,64);memcpy(bs,s,sizeof s);}
  }
  for(int i=0;i<m;i++)if(bon[i])on_out[slot[i]]=1;
  int nb=(int)round(40-bs[0]),cols=0;for(int i=0;i<5;i++)if(bs[4+i]>.5)cols|=1<<i;
  int src[5]={0};
  if(lands)for(int i=0;i<np&&nb>8;i++){int c=pool[i];if(c<0||!j->land[c]||j->v[c]<=0||!fits(j->lcol[c],cols))continue;on_out[i]=1;best+=j->v[c];nb--;if(j->lcol[c]!=31)for(int k=0;k<5;k++)src[k]+=j->lcol[c]>>k&1;}
  /* basics by share of pips, at least one source for each colour */
  double tot=0;for(int i=0;i<5;i++)tot+=bs[4+i];
  double rem[5];int left=nb;for(int i=0;i<5;i++){double x=tot>0?nb*bs[4+i]/tot:nb/5.;bas[i]=(int)floor(x+1e-9);rem[i]=x-bas[i];left-=bas[i];}
  while(left>0){int b=0;for(int i=1;i<5;i++)if(rem[i]>rem[b]+1e-12)b=i;bas[b]++;rem[b]=-1;left--;}
  for(int i=0;i<5;i++)if(bs[4+i]>.5&&bas[i]+src[i]==0){int b=0;for(int k=1;k<5;k++)if(bas[k]>bas[b])b=k;if(bas[b]>1){bas[b]--;bas[i]++;}}
  return best;
}
void build_many(int D,int np,const short*pool,int n,int K,const double*u,const double*v,const double*w,const double*e,const double*kw,const int*mask,const int*land,const int*lcol,int lands,double*score,unsigned char*on,int*bas,int threads){
  J j={n,K,u,v,w,e,kw,mask,land,lcol};
  #pragma omp parallel for num_threads(threads) schedule(dynamic,64)
  for(int d=0;d<D;d++)score[d]=build1(&j,pool+d*np,np,lands,on+d*np,bas+d*5);
}
/* 390's drafter: scores for each pack slot. ops: 5 sums + count of what the seat was passed */
void stage_a(int S,int np,int nk,const short*picks,const short*pack,const double*ops,int n,const double*u,const double*v,const double*w,const int*mask,const int*land,const double*fill,double par,double beta,double opn,double sw,double*out,int threads){
  #pragma omp parallel for num_threads(threads) schedule(static)
  for(int d=0;d<S;d++){
    double op[5]={0},val[10]={0},sum[10][NF],cnt[10]={0},base[10]={0};memset(sum,0,sizeof sum);const double*o=ops+d*6;
    if(o[5]>=2){double mean=0;for(int i=0;i<5;i++){op[i]=o[i]/o[5];mean+=op[i]/5;}for(int i=0;i<5;i++)op[i]-=mean;}
    for(int i=0;i<np;i++){int c=picks[d*np+i];if(c<0||land[c])continue;
      for(int q=0;q<10;q++)if((mask[c]>>q&1)){val[q]+=fmax(0,v[c]-par);if(v[c]>par-.05){for(int k=0;k<NF;k++)sum[q][k]+=u[c*NF+k];cnt[q]++;}}}
    double top=-1e300,tot=0;
    for(int q=0;q<10;q++){val[q]=beta*(val[q]+opn*(op[PA[q]]+op[PB[q]]));if(val[q]>top)top=val[q];}
    for(int q=0;q<10;q++){val[q]=exp(val[q]-top);tot+=val[q];double m=fmax(0,23-cnt[q]);for(int k=0;k<NF;k++)sum[q][k]+=m*fill[k];if(sw!=0)base[q]=shape(w,sum[q],40-sum[q][0]-sum[q][1]);}
    for(int i=0;i<nk;i++){int c=pack[d*nk+i];if(c<0){out[d*nk+i]=-1e9;continue;}
      double x=0;if(land[c])x=-.01;else for(int q=0;q<10;q++){if(!(mask[c]>>q&1))continue;double g=v[c]-par;
        if(sw!=0){double s[NF];for(int k=0;k<NF;k++)s[k]=sum[q][k]-fill[k]+u[c*NF+k];g+=sw*(shape(w,s,40-s[0]-s[1])-base[q]);}
        x+=val[q]/tot*fmax(g,.02*(g-1));}
      out[d*nk+i]=x;}
  }
}
/* network inputs. seat: NG numbers, cand: NC numbers for each pack slot; x: 390's score. Only the seat's own picks, its pack and what it passed go in. */
#define NG 15
#define NC 23
void feats(int S,int np,int nk,int k,int size,const short*picks,const short*pack,const double*ops,int n,const double*u,const double*v,const double*w,const int*mask,const int*land,const int*lcol,const double*fill,double par,double beta,double opn,double sw,int K,const double*e,const double*kw,float*seat,float*cand,int threads){
  const double U=1/.07;
  #pragma omp parallel for num_threads(threads) schedule(static)
  for(int d=0;d<S;d++){
    double op[5]={0},val[10]={0},sum[10][NF],cnt[10]={0},base[10],pr[10],raw[10];memset(sum,0,sizeof sum);const double*o=ops+d*6;
    if(o[5]>=2){double mean=0;for(int i=0;i<5;i++){op[i]=o[i]/o[5];mean+=op[i]/5;}for(int i=0;i<5;i++)op[i]-=mean;}
    for(int i=0;i<np;i++){int c=picks[d*np+i];if(c<0||land[c])continue;
      for(int q=0;q<10;q++)if((mask[c]>>q&1)){val[q]+=fmax(0,v[c]-par);if(v[c]>par-.05){for(int h=0;h<NF;h++)sum[q][h]+=u[c*NF+h];cnt[q]++;}}}
    double top=-1e300,tot=0;int ord[10];
    for(int q=0;q<10;q++){raw[q]=val[q]+opn*(op[PA[q]]+op[PB[q]]);if(raw[q]>top)top=raw[q];ord[q]=q;}
    for(int q=0;q<10;q++){pr[q]=exp(beta*(raw[q]-top));tot+=pr[q];double m=fmax(0,23-cnt[q]);for(int h=0;h<NF;h++)sum[q][h]+=m*fill[h];base[q]=shape(w,sum[q],40-sum[q][0]-sum[q][1]);}
    for(int q=0;q<10;q++)pr[q]/=tot;
    for(int a=1;a<10;a++)for(int b=a;b>0&&pr[ord[b]]>pr[ord[b-1]];b--){int t=ord[b];ord[b]=ord[b-1];ord[b-1]=t;}
    float*g=seat+d*NG;for(int t=0;t<3;t++){int q=ord[t];g[t]=pr[q];g[3+t]=raw[q]*2;g[6+t]=cnt[q]/23;}
    g[9]=(op[PA[ord[0]]]+op[PB[ord[0]]])*U/4;g[10]=k/(3.f*size);g[11]=(k%size)/(float)size;for(int i=0;i<3;i++)g[12+i]=k/size==i;
    double X[32],mx=-1e9;int npos=0;double fk[MAXK]={0};{int t0=ord[0];for(int h=0;h<np;h++){int c=picks[d*np+h];if(c>=0&&!land[c]&&(mask[c]>>t0&1))for(int z=0;z<K;z++)fk[z]+=e[c*K+z];}}
    for(int i=0;i<nk;i++){float*f=cand+(d*nk+i)*NC;memset(f,0,sizeof(float)*NC);int c=pack[d*nk+i];X[i]=-1e9;if(c<0)continue;
      double x=0,po=0,gg=v[c]-par;f[2]=land[c];
      if(land[c]){x=-.01;int al=1<<PA[ord[0]]|1<<PB[ord[0]];f[3]=lcol[c]!=31&&!(al&~lcol[c]);f[4]=lcol[c]==31;f[1]=v[c]*U;for(int q=0;q<10;q++)if(!((1<<PA[q]|1<<PB[q])&~lcol[c]))po+=pr[q];}
      else{f[1]=gg*U;for(int q=0;q<10;q++){if(!(mask[c]>>q&1))continue;double s[NF],G=gg;for(int h=0;h<NF;h++)s[h]=sum[q][h]-fill[h]+u[c*NF+h];G+=sw*(shape(w,s,40-s[0]-s[1])-base[q]);
          x+=pr[q]*fmax(G,.02*(G-1));po+=pr[q];for(int t=0;t<3;t++)if(ord[t]==q){f[5+t]=1;f[8+t]=G*U;}}}
      f[0]=x*U;{double y=0;for(int z=0;z<K;z++)y+=2*kw[z]*fk[z]*e[c*K+z];f[22]=y*U;}f[11]=po;{int z=0;for(int h=4;h<9;h++)z+=u[c*NF+h]>0;f[12]=z;}f[13]=u[c*NF+3]/4;f[14]=u[c*NF+2];
      for(int h=9;h<15;h++)if(u[c*NF+h]>0)f[15]=sum[ord[0]][h]/4;
      f[16]=sum[ord[0]][2]/15;int own=0;for(int h=0;h<np;h++)own+=picks[d*np+h]==c;f[17]=own;X[i]=x;if(x>mx)mx=x;npos+=x>.02;}
    for(int i=0;i<nk;i++)if(X[i]>-1e8){float*f=cand+(d*nk+i)*NC;int r=0;for(int h=0;h<nk;h++)r+=X[h]>X[i];f[18]=r/7.f;f[19]=(mx-X[i])*U;f[20]=npos/7.f;f[21]=1;}
  }
}
