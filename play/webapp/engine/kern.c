typedef float f4 __attribute__((vector_size(16), aligned(4)));
#define HS(v) ((v)[0]+(v)[1]+(v)[2]+(v)[3])
static inline float dot(const float*a,const float*b,int k){f4 v0={0},v1={0};int t=0;
 for(;t+8<=k;t+=8){v0+=*(const f4*)(a+t)**(const f4*)(b+t);v1+=*(const f4*)(a+t+4)**(const f4*)(b+t+4);}
 v0+=v1;float s=HS(v0);for(;t<k;t++)s+=a[t]*b[t];return s;}
__attribute__((export_name("gemmNT"))) void gemmNT(int m,int n,int k,const float*a,int lda,const float*b,int ldb,float beta,float*c,int ldc){
 int i=0;
 for(;i+2<=m;i+=2){int j=0;
  for(;j+4<=n;j+=4){f4 s0={0},s1={0},s2={0},s3={0},s4={0},s5={0},s6={0},s7={0};
   const float*a0=a+i*lda,*a1=a0+lda,*b0=b+j*ldb,*b1=b0+ldb,*b2=b1+ldb,*b3=b2+ldb;int t=0;
   for(;t+4<=k;t+=4){f4 x=*(const f4*)(a0+t),y=*(const f4*)(a1+t),p=*(const f4*)(b0+t),q=*(const f4*)(b1+t),r=*(const f4*)(b2+t),u=*(const f4*)(b3+t);
    s0+=x*p;s1+=x*q;s2+=x*r;s3+=x*u;s4+=y*p;s5+=y*q;s6+=y*r;s7+=y*u;}
   float v[8]; v[0]=HS(s0);v[1]=HS(s1);v[2]=HS(s2);v[3]=HS(s3);v[4]=HS(s4);v[5]=HS(s5);v[6]=HS(s6);v[7]=HS(s7);
   for(;t<k;t++){float x=a0[t],y=a1[t];v[0]+=x*b0[t];v[1]+=x*b1[t];v[2]+=x*b2[t];v[3]+=x*b3[t];v[4]+=y*b0[t];v[5]+=y*b1[t];v[6]+=y*b2[t];v[7]+=y*b3[t];}
   for(int h=0;h<4;h++){c[i*ldc+j+h]=beta*c[i*ldc+j+h]+v[h];c[(i+1)*ldc+j+h]=beta*c[(i+1)*ldc+j+h]+v[4+h];}
  }
  for(;j<n;j++){c[i*ldc+j]=beta*c[i*ldc+j]+dot(a+i*lda,b+j*ldb,k);c[(i+1)*ldc+j]=beta*c[(i+1)*ldc+j]+dot(a+(i+1)*lda,b+j*ldb,k);}
 }
 for(;i<m;i++)for(int j=0;j<n;j++)c[i*ldc+j]=beta*c[i*ldc+j]+dot(a+i*lda,b+j*ldb,k);
}
__attribute__((export_name("gemmNN"))) void gemmNN(int m,int n,int k,const float*a,int lda,const float*b,int ldb,float beta,float*c,int ldc){
 for(int i=0;i<m;i++){float*cr=c+i*ldc;
  for(int j=0;j<n;j++)cr[j]=beta==0?0:cr[j]*beta;
  for(int t=0;t<k;t++){float x=a[i*lda+t];const float*br=b+t*ldb;f4 xv={x,x,x,x};int j=0;
   for(;j+4<=n;j+=4)*(f4*)(cr+j)+=*(const f4*)(br+j)*xv;
   for(;j<n;j++)cr[j]+=x*br[j];}
 }
}
