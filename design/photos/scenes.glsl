#version 300 es
precision highp float;
// Made-up holiday photos: an island with crater lakes, cliffs, a volcano, a small town and two people. Nothing here is real.
uniform vec2 R, off;
uniform float scene, seed, tod, cx, cy, zoom, who, var, layer;
out vec4 o;
#define PI 3.14159265

float h1(float n){return fract(sin(n*127.1+seed*3.7)*43758.5453);}
float h2(vec2 p){p=fract(p*vec2(123.34,456.21)+seed*.013);p+=dot(p,p+45.32);return fract(p.x*p.y);}
vec2 h22(vec2 p){float n=h2(p);return vec2(n,h2(p+n+7.1));}
float vn(vec2 p){vec2 i=floor(p),f=fract(p);f=f*f*f*(f*(f*6.-15.)+10.);return mix(mix(h2(i),h2(i+vec2(1,0)),f.x),mix(h2(i+vec2(0,1)),h2(i+vec2(1,1)),f.x),f.y);}
const mat2 M=mat2(.8,.6,-.6,.8);
float fbm(vec2 p,int n){float a=.5,s=0.;for(int i=0;i<n;i++){s+=a*vn(p);p=M*p*2.03+3.1;a*=.5;}return s;}
float voro(vec2 p,out float id){vec2 i=floor(p),f=fract(p);float a=9.,b=9.;id=0.;for(int y=-1;y<=1;y++)for(int x=-1;x<=1;x++){vec2 g=vec2(x,y),r=g+h22(i+g)-f;float d=dot(r,r);if(d<a){b=a;a=d;id=h2(i+g+.5);}else if(d<b)b=d;}return sqrt(b)-sqrt(a);}
float smin(float a,float b,float k){float h=max(k-abs(a-b),0.)/k;return min(a,b)-h*h*k*.25;}

// Light through the day. 0 is dawn, .35 noon, .7 golden, .85 sunset, 1 dusk.
vec3 sunDir(){float e=mix(.07,.95,1.-pow(abs(tod-.35)/.65,1.3));float az=mix(-.9,.55,tod)+h1(3.)*.3;return normalize(vec3(sin(az)*1.2,max(e,.035),cos(az)));}
vec3 sunCol(){float g=smoothstep(.5,.85,tod)+smoothstep(.2,.0,tod);return mix(vec3(1.,.93,.82)*3.0,vec3(1.,.47,.18)*2.6,clamp(g,0.,1.))*mix(1.,.35,smoothstep(.88,1.,tod));}
vec3 sky(vec3 d,vec3 s){
  float g=clamp(smoothstep(.5,.85,tod)+smoothstep(.2,.0,tod),0.,1.),k=smoothstep(.86,1.,tod);
  float y=max(d.y,0.);
  vec3 top=mix(vec3(.16,.36,.72),vec3(.17,.25,.48),g),hor=mix(vec3(.58,.74,.90),vec3(1.,.50,.22),g);
  top=mix(top,vec3(.05,.07,.18),k);hor=mix(hor,vec3(.62,.30,.36),k);
  vec3 c=mix(hor,top,pow(y,.48));
  float sd=max(dot(d,s),0.);
  c+=sunCol()*(.10*pow(sd,8.)+.22*pow(sd,64.)+3.*smoothstep(.9994,.9998,sd));
  if(d.y>.01){
    vec2 q=d.xz/(d.y+.12)*1.1+seed;
    float cv=fbm(q,6),th=mix(.44,.62,h1(9.));
    float m=smoothstep(th,th+.28,cv)*smoothstep(.01,.16,d.y);
    float l=clamp((cv-fbm(q+s.xz*.18,5))*3.+.5,0.,1.);
    vec3 cc=mix(mix(vec3(.55,.60,.68),vec3(.42,.28,.36),g),mix(vec3(1.),vec3(1.,.70,.50),g),l)*mix(1.,.45,k);
    c=mix(c,cc,m*.85);
  }
  return c;
}

float land(vec2 p,int n){
  float f=fbm(p*.55+seed*1.7,n);
  if(scene<.5){ // a lake in a crater
    float r=length(p*vec2(1.,.85))+(fbm(p*.6+9.,3)-.5)*1.6;
    return 1.9*smoothstep(1.7,4.4,r)-.28+f*1.25*smoothstep(1.2,4.,r)-.25+.8*smoothstep(1.1,.0,length(p-vec2(-1.1,.3)))*f-.9*smoothstep(5.,9.,r);
  }
  if(scene<1.5){ // cliffs along the sea
    float e=p.x+.9*sin(p.y*.45+seed)+(f-.5)*2.6;
    return -.6+smoothstep(.35,-.25,e)*(1.25+.9*f)+smoothstep(0.,-6.,p.x)*1.4*f+(fbm(p*2.6,n)-.5)*.35*smoothstep(.5,-.3,e);
  }
  if(scene<2.5) return f*2.6-.35+pow(fbm(p*.22+4.,3),2.)*3.; // hills
  float r=length(p-vec2(1.,9.)); // a volcano across the water
  return 4.6*exp(-r*.42)+(f-.5)*(.35+.5*exp(-r*.3))-.62-smoothstep(-1.,2.,p.y)*.35;
}
vec3 nrm(vec2 p,float e,int n){return normalize(vec3(land(p-vec2(e,0),n)-land(p+vec2(e,0),n),2.*e,land(p-vec2(0,e),n)-land(p+vec2(0,e),n)));}
float hit(vec3 ro,vec3 rd,float mx){float t=.02,l=0.;for(int i=0;i<260;i++){vec3 p=ro+rd*t;float h=p.y-land(p.xz,7);if(h<.0015*t){float a=l,b=t;for(int j=0;j<5;j++){float m=(a+b)*.5;vec3 q=ro+rd*m;if(q.y<land(q.xz,8))b=m;else a=m;}return b;}l=t;t+=max(h*.42,.004+.003*t);if(t>mx||p.y>8.)break;}return -1.;}
float shade(vec3 p,vec3 s){float r=1.,t=.04;for(int i=0;i<36;i++){vec3 q=p+s*t;float h=q.y-land(q.xz,5);r=min(r,10.*h/t);t+=clamp(h,.03,.35);if(r<.01||t>7.)break;}return clamp(r,0.,1.);}

vec3 ground(vec3 p,float t,vec3 rd,vec3 s){
  vec3 n=nrm(p.xz,.0025*max(t,.6),8),big=nrm(p.xz,.12,4);
  float slope=big.y,id,e=voro(p.xz*1.7+.3*vec2(vn(p.xz*2.),vn(p.xz*2.+9.)),id);
  float fine=fbm(p.xz*16.,5),mid=fbm(p.xz*3.1,4);
  vec3 grass=mix(vec3(.10,.19,.035),vec3(.27,.36,.07),mid);
  grass=mix(grass,mix(vec3(.13,.25,.05),vec3(.38,.41,.12),id),.6*smoothstep(.86,.96,slope));
  grass*=.65+.7*fine;
  float trees=smoothstep(.50,.62,fbm(p.xz*2.2+20.,5))*smoothstep(.7,.86,slope);
  vec3 wood=vec3(.028,.065,.022)*(.5+1.3*fbm(p.xz*34.,3));
  vec3 c=mix(grass,wood,trees);
  c=mix(c,vec3(.025,.06,.03),smoothstep(.07,.02,e)*smoothstep(.86,.95,slope)*(1.-trees)*.8);
  vec3 rock=mix(vec3(.10,.085,.075),vec3(.24,.19,.15),fbm(vec2(p.x+p.z,p.y*7.)*2.,5));
  c=mix(c,rock,smoothstep(.80,.62,slope+(fine-.5)*.2));
  if(scene>2.5)c=mix(c,rock*.7+vec3(.02,.01,.02),smoothstep(.7,2.2,p.y));
  c=mix(c,vec3(.09,.08,.075),smoothstep(.07,.0,p.y+fine*.03));
  float sh=shade(p+n*.01,s),d=max(dot(n,s),0.);
  vec3 amb=sky(normalize(vec3(.1,1.,.1)),s)*.55+vec3(.06);
  return c*(d*sh*sunCol()*1.25+amb*(.45+.55*n.y)*(.6+.5*fine)+vec3(.12,.1,.05)*max(-dot(n,s),0.)*sunCol()*.3);
}
vec3 haze(vec3 c,vec3 rd,float t,vec3 s){
  float dens=scene>1.5&&scene<2.5?.085:scene>2.5?.018:.022;
  float f=1.-exp(-t*dens-t*t*(scene>2.5?.0005:.0014));
  vec3 hc=sky(normalize(vec3(rd.x,.03,rd.z)),s)*.92;
  return mix(c,hc*mix(1.,.8,smoothstep(.6,.85,tod)),f);
}
vec3 world(vec3 ro,vec3 rd,vec3 s){
  float t=hit(ro,rd,34.),w=rd.y<0.?-ro.y/rd.y:1e5;
  if(w<60.&&(t<0.||w<t)){
    vec3 p=ro+rd*w;
    float dep=max(-land(p.xz,5),0.);
    vec2 q=p.xz*vec2(5.,7.);float e=.06;
    float a=fbm(q,4),bx=fbm(q+vec2(e,0),4)-a,bz=fbm(q+vec2(0,e),4)-a;
    float calm=(scene<.5?.10:.5)/(1.+w*.12);
    vec3 n=normalize(vec3(-bx/e*calm*.35,1.,-bz/e*calm*.35));
    vec3 rf=reflect(rd,n);rf.y=abs(rf.y)+.002;
    float fr=.03+.97*pow(1.-max(dot(-rd,n),0.),5.);
    vec3 rc=sky(rf,s);
    float rt=hit(p+vec3(0,.004,0),rf,14.);
    if(rt>0.){vec3 g=p+rf*rt;rc=haze(ground(g,rt+w,rf,s),rf,rt,s);}
    vec3 deep=scene<.5?mix(vec3(.02,.12,.13),vec3(.015,.10,.20),h1(4.)):vec3(.01,.075,.13);
    vec3 shoal=scene<.5?vec3(.07,.30,.24):vec3(.05,.32,.33);
    vec3 body=mix(shoal,deep,smoothstep(0.,.35,dep))*(max(s.y,.12)*sunCol()*.55+.35);
    vec3 c=mix(body,rc,clamp(fr,0.,1.));
    c+=sunCol()*pow(max(dot(rf,s),0.),scene<.5?700.:160.)*1.3;
    float foam=smoothstep(.10,.0,dep+.05*fbm(p.xz*18.,4)-.02)*smoothstep(.42,.62,fbm(p.xz*12.,4));
    if(scene>.5)c=mix(c,vec3(.85)*(sunCol()*.3+.3),foam*.9);
    return haze(c,rd,w,s);
  }
  if(t>0.)return haze(ground(ro+rd*t,t,rd,s),rd,t,s);
  return sky(rd,s);
}

// Two people, seen from behind or up close.
float cap(vec3 p,vec3 a,vec3 b,float r1,float r2){vec3 pa=p-a,ba=b-a;float h=clamp(dot(pa,ba)/dot(ba,ba),0.,1.);return length(pa-ba*h)-mix(r1,r2,h);}
float ell(vec3 p,vec3 r){float k=length(p/r),j=length(p/(r*r));return k*(k-1.)/max(j,1e-4);}
float box(vec3 p,vec3 b,float r){vec3 q=abs(p)-b;return length(max(q,0.))+min(max(q.x,max(q.y,q.z)),0.)-r;}
vec2 mn(vec2 a,vec2 b){return a.x<b.x?a:b;}
// 1 skin, 2 hair, 3 top, 4 trousers, 5 bag, 6 hat, 7 glass, 8 lips
vec2 person(vec3 p,float w,float back){
  float sg=w<.5?1.:-1.;
  vec3 q=p;q.x*=sg;
  vec2 d=vec2(1e3,0.);
  float lean=.04;
  d=mn(d,vec2(smin(cap(q,vec3(.10,.95,0),vec3(.13,.08,.02),.10,.055),cap(q,vec3(-.10,.95,0),vec3(-.12,.08,-.05),.10,.055),.04),4.));
  float torso=smin(ell(q-vec3(0,1.24,0),vec3(.21,.32,.135)),box(q-vec3(0,1.43,0),vec3(.13,.02,.03),.075),.12);
  float arm=min(cap(q,vec3(.24,1.42,0),vec3(.33,1.13,.06),.066,.052),cap(q,vec3(-.24,1.42,0),vec3(-.31,1.12,-.04),.066,.052));
  float fore=min(cap(q,vec3(.33,1.13,.06),vec3(.25,.90,.16),.048,.036),cap(q,vec3(-.31,1.12,-.04),vec3(-.26,.88,.10),.048,.036));
  d=mn(d,vec2(smin(torso,arm,.06),3.));
  d=mn(d,vec2(w<.5?fore:min(fore,1e3),w<.5?1.:3.));
  vec3 h=q-vec3(.0,1.70,.0);
  float tilt=(h1(40.)-.5)*.34;h.xy*=mat2(cos(tilt),sin(tilt),-sin(tilt),cos(tilt));
  float hd=smin(ell(h,vec3(.082,.108,.098)),ell(h-vec3(0,-.055,.018),vec3(.060,.062,.070)),.05);
  hd=smin(hd,ell(h-vec3(0,-.012,.098),vec3(.014,.026,.020)),.018);
  hd=smin(hd,cap(q,vec3(0,1.48,-.01),vec3(0,1.62,-.005),.050,.044),.04);
  hd=min(hd,ell(vec3(abs(h.x),h.yz)-vec3(.084,-.008,-.002),vec3(.012,.026,.018)));
  float mouth=ell(h-vec3(0,-.058+4.5*h.x*h.x,.086),vec3(.028,.0065,.012));
  d=mn(d,vec2(hd,1.));d=mn(d,vec2(mouth,8.));
  float hr;
  if(w<.5){hr=max(ell(h-vec3(0,.022,-.018),vec3(.099,.112,.108)),-(ell(h-vec3(0,-.035,.10),vec3(.076,.092,.095))));hr=min(hr,smin(ell(h-vec3(0,-.11,-.065),vec3(.095,.155,.052)),ell(h-vec3(.02,-.2,-.07),vec3(.075,.12,.045)),.05));}
  else hr=max(ell(h-vec3(0,.020,-.014),vec3(.091,.108,.104)),-(ell(h-vec3(0,-.055,.09),vec3(.085,.108,.108))));
  hr+=.0025*sin(h.x*210.+h.y*40.);
  d=mn(d,vec2(hr,2.));
  if(w<.5&&h1(21.)>.35){float br=max(abs(h.y-.052+.35*h.z*h.z)-.004,length(h.xz-vec2(0,-.01))-.185);float cr=max(ell(h-vec3(0,.055,-.008),vec3(.101,.085,.108)),-(h.y-.05));d=mn(d,vec2(min(br,cr)*.8,6.));}
  vec3 g=vec3(abs(h.x)-.036,h.y-.010,h.z-.088-.0);
  float gl=box(g,vec3(.018,.010,.001),.010);
  float tem=box(vec3(abs(h.x)-.084,h.y-.013,h.z-.03),vec3(.0015,.004,.055),.0015);
  d=mn(d,vec2(min(gl,tem),7.));
  if(w>.5&&back>.5)d=mn(d,vec2(box(q-vec3(0,1.26,-.20),vec3(.11,.17,.05),.05),5.));
  return d;
}
vec2 pair(vec3 p){
  vec2 d=vec2(1e3,0.);
  if(who<.5||who>1.5)d=mn(d,person(p-vec3(who>1.5?-.24:0.,0,0),0.,1.));
  if(who>.5)d=mn(d,person((p-vec3(who>1.5?.24:0.,0,0))/1.06,1.,1.)*vec2(1.06,1.));
  return d;
}
bool people(vec3 ro,vec3 rd,vec3 s,out vec3 c,float close){
  float t=0.;vec2 d;bool ok=false;
  for(int i=0;i<150;i++){d=pair(ro+rd*t);if(d.x<.0006){ok=true;break;}t+=d.x*.8;if(t>9.)break;}
  if(!ok)return false;
  vec3 p=ro+rd*t;vec2 e=vec2(.0008,0.);
  vec3 n=normalize(vec3(pair(p+e.xyy).x-pair(p-e.xyy).x,pair(p+e.yxy).x-pair(p-e.yxy).x,pair(p+e.yyx).x-pair(p-e.yyx).x));
  bool first=who<.5||(who>1.5&&p.x<0.);float m=d.y;vec3 a;
  vec3 top1=h1(30.)<.5?vec3(.62,.16,.09):vec3(.75,.58,.18),top2=h1(31.)<.5?vec3(.10,.19,.26):vec3(.20,.26,.17);
  if(m<1.5)a=first?vec3(.66,.42,.30):vec3(.56,.34,.23);
  else if(m<2.5)a=first?vec3(.13,.062,.03):vec3(.035,.024,.02);
  else if(m<3.5)a=first?top1:top2;
  else if(m<4.5)a=first?vec3(.09,.12,.18):vec3(.20,.17,.12);
  else if(m<5.5)a=vec3(.50,.33,.10);
  else if(m<6.5)a=vec3(.66,.50,.30);
  else if(m<7.5)a=vec3(.012);
  else a=vec3(.60,.22,.19);
  if(m>2.5&&m<6.5)a*=.8+.4*fbm(p.xy*90.,3);
  float sh=1.,tt=.015;for(int i=0;i<30;i++){float q=pair(p+n*.003+s*tt).x;sh=min(sh,9.*q/tt);tt+=clamp(q,.008,.08);if(sh<.01||tt>1.2)break;}sh=clamp(sh,0.,1.);
  float ao=clamp(.35+pair(p+n*.05).x*13.,0.,1.);
  float dif=max(dot(n,s),0.);vec3 sk=sky(normalize(vec3(n.x,abs(n.y)+.25,n.z)),s);
  float wrap=m<1.5?max((dot(n,s)+.35)/1.35,0.)*.5:0.;
  c=a*(sunCol()*(dif*sh*1.1+wrap*vec3(.8,.35,.22))+sk*ao*.75+vec3(.10,.09,.07));
  float rim=pow(1.-max(dot(n,-rd),0.),3.);
  c+=sunCol()*rim*.10*sh+sk*rim*.12*ao;
  if(m>6.5&&m<7.5){vec3 r=reflect(rd,n);c=vec3(.01)+sky(normalize(vec3(r.x,abs(r.y),r.z)),s)*.32+sunCol()*pow(max(dot(r,s),0.),80.);}
  return true;
}

mat3 look(vec3 ro,vec3 ta){vec3 f=normalize(ta-ro),r=normalize(cross(vec3(0,1,0),f));return mat3(r,cross(f,r),f);}

vec3 landscape(vec2 uv,bool folk,float close){
  vec3 s=sunDir();vec3 ro,ta;float fl=1.5*zoom;
  if(scene<.5){float a=h1(1.)*6.28;ro=vec3(sin(a)*5.0,0.,cos(a)*5.0);ro.y=max(land(ro.xz,6),1.2)+.75;ta=vec3(cx*1.5,.62+cy*2.,cx*1.);}
  else if(scene<1.5){ro=vec3(1.5+h1(1.)*.6,.85+h1(2.)*.5,-5.);ta=vec3(-.55+cx*3.,.45+cy*3.,2.);}
  else if(scene<2.5){float a=h1(1.)*6.28;ro=vec3(sin(a)*7.,0.,cos(a)*7.);ro.y=land(ro.xz,6)+.9;ta=ro+vec3(sin(a*3.+cx*2.),-.13+cy,cos(a*3.+cx*2.))*4.;}
  else{ro=vec3(cx*3.,.42+h1(2.)*.25,-3.6);ta=vec3(.6+cx*4.,.85+cy*3.,6.);}
  mat3 m=look(ro,ta);vec3 rd=m*normalize(vec3(uv,fl));
  vec3 c=layer>.5?vec3(-1.):world(ro,rd,s);
  if(folk){
    vec3 pr,pd,col,ls=normalize(transpose(m)*s);
    if(close>.5){pr=vec3(.03+cx*.3,1.69+cy*.2,1.22/zoom);pd=normalize(vec3(-uv.x,uv.y-.05,-2.1));ls=normalize(vec3(-ls.x*.7+.35,abs(ls.y)*.6+.35,.75));
      }
    else{pr=vec3(cx*.5+(h1(5.)-.5)*1.1,1.55,-4.3/zoom);pd=normalize(vec3(uv.x,uv.y+.16,1.75));}
    if(people(pr,pd,ls,col,close))c=col;
  }
  return c;
}

// Blue hydrangeas, close up.
vec3 flowers(vec2 uv){
  vec3 c=mix(vec3(.02,.06,.02),vec3(.12,.22,.05),fbm(uv*2.2+seed,4));
  for(int i=0;i<34;i++){float f=float(i);vec2 p=(vec2(h1(f),h1(f+40.))-.5)*vec2(2.6,2.2);float r=.05+.10*h1(f+80.);float d=length(uv-p)-r;c+=mix(vec3(.30,.38,.13),vec3(.22,.28,.62),h1(f+7.))*smoothstep(.02,-.02,d)*.11;}
  for(int k=0;k<5;k++){
    float K=float(k);vec2 cc=(vec2(h1(K+200.),h1(K+220.))-.5)*vec2(1.5,1.05)+vec2(cx,cy);float RR=(.27+.16*h1(K+240.))*zoom;
    vec3 hue=mix(vec3(.23,.33,.80),vec3(.50,.36,.80),h1(K+260.));
    for(int j=0;j<90;j++){float J=float(j)+K*100.;
      float a=J*2.39996,r=sqrt((float(j)+.5)/90.);vec2 q=cc+vec2(cos(a),sin(a))*r*RR;vec2 u=uv-q;float sz=RR*.17*(1.-.30*r*r);
      float an=h1(J)*6.28;u=mat2(cos(an),sin(an),-sin(an),cos(an))*u/sz;
      float th=atan(u.y,u.x),l=length(u),pet=pow(abs(cos(th*2.)),.55);
      float d=l-(.42+.62*pet);
      if(d<.0||d<.35){float sh=smoothstep(.35,0.,d);c*=mix(1.,.62,sh*(1.-step(d,0.)));}
      if(d<.02){float lit=.55+.55*dot(normalize(vec3((q-cc)/RR,.55)),normalize(vec3(-.45,.65,.6)));
        vec3 pc=mix(hue*1.12,vec3(.80,.84,1.),.20+.32*h1(J+3.))*(.42+.62*l)*lit*(.86+.14*cos(l*16.+th*8.));
        pc=mix(pc,vec3(.70,.74,.48)*lit,smoothstep(.17,.10,l));c=mix(c,pc,smoothstep(.02,-.03,d));}
    }
  }
  return c*1.7;
}

// White walls, black stone and a painted door.
vec3 street(vec2 uv){
  vec2 p=uv/zoom+vec2(cx+h1(1.)*1.,cy);float n=fbm(p*5.,6),fine=fbm(p*60.,3);
  vec3 wall=mix(vec3(.86,.82,.74),h1(2.)<.4?vec3(.86,.62,.22):vec3(.90,.88,.83),.8)*(.80+.24*n)*(.92+.14*fine);
  vec3 stone=vec3(.115,.11,.11)*(.6+.9*fbm(p*30.,4));vec3 c=wall;
  vec3 paint=h1(3.)<.34?vec3(.05,.22,.42):h1(3.)<.67?vec3(.07,.30,.20):vec3(.52,.10,.07);
  float gy=p.y+.52;
  for(int i=-2;i<=2;i++){
    vec2 q=p-vec2(float(i)*.62+.1,0.);bool door=(i==0);
    vec2 ce=door?vec2(0.,-.20):vec2(0.,.02),hs=door?vec2(.150,.33):vec2(.125,.18);
    vec2 a=abs(q-ce)-hs;float d=max(a.x,a.y);
    if(d<.052&&d>0.){float seam=step(.93,fract((q.y+q.x)*9.));c=stone*(1.-.4*seam)*1.2;}
    if(d<=0.){
      if(door){float pn=max(abs(abs(q.x)-.072)-.045,abs(abs(q.y+.2)-.15)-.115);c=paint*(.8+.4*fbm(q*vec2(60.,6.),3))*(1.-.45*smoothstep(.012,.0,abs(pn)))*(1.-.6*smoothstep(.004,.0,abs(q.x)));if(length(q-vec2(.022,-.22))<.009)c=vec3(.9,.7,.3);}
      else{float bars=min(abs(fract(q.x*8.+.5)-.5),abs(fract((q.y-.02)*8.3+.5)-.5));c=mix(vec3(.04,.06,.08)+vec3(.10,.14,.18)*fbm(q*4.+float(i),3)*2.,vec3(.86),smoothstep(.10,.06,bars));if(max(a.x,a.y)>-.017)c=vec3(.88);}
      c*=mix(.45,1.,smoothstep(0.,.06,-a.y));c*=mix(.6,1.,smoothstep(0.,.03,hs.x-(-q.x+0.)));
    }
    if(!door){vec2 b=q-vec2(0.,-.215);if(abs(b.x)<.15&&abs(b.y)<.03)c=vec3(.42,.19,.10)*(.8+.4*fine);
      for(int j=0;j<22;j++){float J=float(j)+float(i)*50.;vec2 f=q-vec2((h1(J)-.5)*.30,-.17+(h1(J+9.)-.35)*.10);float r=.016+.016*h1(J+5.);if(length(f)<r*1.4)c=mix(vec3(.05,.16,.04),vec3(.12,.28,.07),h1(J+2.));if(h1(J+6.)<.55&&length(f-vec2(.006))<r)c=(h1(J+7.)<.5?vec3(.80,.10,.16):vec3(.92,.42,.55))*(.6+20.*length(f));}}
  }
  if(p.y<-.38)c=stone*(.9+.3*step(.95,fract(p.x*4.)));
  if(gy<.0){vec2 q=vec2(p.x/(.35-gy*1.6),1./(.3-gy));float t=voro(q*vec2(5.,9.),n);c=mix(vec3(.05),vec3(.30,.29,.28)*(.6+.7*n),smoothstep(.02,.12,t));}
  float sl=p.y-p.x*.62-.12-.25*(h1(8.)-.5)+.03*sin(p.x*21.)*step(.0,sin(p.x*9.));float sun=smoothstep(-.006,.006,-sl);
  vec3 L=mix(vec3(.24,.31,.44),mix(vec3(1.5,1.36,1.12),vec3(1.6,1.05,.62),smoothstep(.5,.85,tod)),sun);
  return c*L;
}

// Lunch: oranges in a bowl, from above and a bit to the side.
vec2 food(vec3 p){
  vec2 d=vec2(p.y,1.);vec3 q=p-vec3(0,.27,0);
  float r=length(p.xz);float bowl=max(abs(length(p-vec3(0,.62,0))-.60)-.018,p.y-.42);d=mn(d,vec2(bowl,2.));
  for(int i=0;i<8;i++){float f=float(i);float a=f*1.256+seed,rr=i<5?.27:.12;if(i==5)rr=.13;vec3 c=vec3(cos(a)*rr,i<5?.30:.45,sin(a)*rr);d=mn(d,vec2(length(p-c)-.150-.0012*sin(p.x*170.)*sin(p.y*170.)*sin(p.z*170.),3.+f*.01));}
  vec3 g=p-vec3(.86,0,.42);float gl=max(abs(length(g.xz)-.15-.05*g.y)-.008,abs(g.y-.24)-.24);d=mn(d,vec2(gl,4.));
  d=mn(d,vec2(max(length(g.xz)-.142-.05*g.y,abs(g.y-.17)-.15),5.));
  vec3 k=p-vec3(-.92,.03,.28);d=mn(d,vec2(max(length(k.xz)-.34,abs(k.y)-.018)-.008,2.));
  for(int i=0;i<3;i++){float f=float(i);vec3 b=k-vec3(cos(f*2.1+1.)*.15,.075,sin(f*2.1+1.)*.15);d=mn(d,vec2(ell(b,vec3(.12,.055,.085)),6.));}
  return d;
}
vec3 lunch(vec2 uv){
  vec3 ro=vec3(cx*1.4+.15*sin(seed),2.05,-1.75)/zoom,ta=vec3(cx*.6,.12,.12);vec3 rd=look(ro,ta)*normalize(vec3(uv,1.7));vec3 s=normalize(vec3(-.75,.62,.42));
  float t=.5;vec2 d;for(int i=0;i<140;i++){d=food(ro+rd*t);if(d.x<.001)break;t+=d.x*.8;}
  vec3 p=ro+rd*t;vec2 e=vec2(.001,0.);vec3 n=normalize(vec3(food(p+e.xyy).x-food(p-e.xyy).x,food(p+e.yxy).x-food(p-e.yxy).x,food(p+e.yyx).x-food(p-e.yyx).x));
  vec3 a;float m=d.y,sp=0.;
  if(m<1.5){float b=floor(p.x*2.6);float g=fbm(vec2(p.x*24.+b*5.,p.z*1.6+b*3.),6);a=mix(vec3(.17,.09,.045),vec3(.42,.26,.14),g)*(.75+.35*h1(b));a*=smoothstep(0.,.02,abs(fract(p.x*2.6)-.5+.5)*.3)*.5+.5;sp=.15;}
  else if(m<2.5){a=p.x<-.4||fbm(p.xz*3.,2)>.0&&p.y>.395?vec3(.82,.80,.75):vec3(.10,.24,.42);sp=.7;}
  else if(m<3.9){a=mix(vec3(.92,.33,.03),vec3(.96,.50,.06),fbm(p.xy*9.+m*90.,3));sp=.5;}
  else if(m<4.5){a=vec3(.75,.80,.80);sp=1.;}
  else if(m<5.5){a=vec3(.72,.36,.03);sp=.8;}
  else{a=mix(vec3(.62,.36,.14),vec3(.82,.60,.34),fbm(p.xz*22.,4));}
  float sh=1.,tt=.02;for(int i=0;i<44;i++){float q=food(p+n*.004+s*tt).x;sh=min(sh,14.*q/tt);tt+=clamp(q,.01,.12);if(sh<.01||tt>3.)break;}sh=clamp(sh,0.,1.);
  sh*=.35+.65*smoothstep(.40,.60,fbm(p.xz*1.7+seed,4));
  float ao=clamp(.25+food(p+n*.09).x*8.,0.,1.);
  vec3 c=a*(vec3(1.9,1.6,1.2)*max(dot(n,s),0.)*sh+vec3(.42,.50,.62)*ao);
  c+=sp*vec3(1.3,1.2,1.)*pow(max(dot(reflect(rd,n),s),0.),50.)*sh+sp*.06*ao;
  return c;
}

// The harbour after dark. With var above .5 it's all out of focus.
vec3 night(vec2 uv){
  vec2 p=uv/zoom+vec2(cx,cy);float hz=-.10;bool wet=p.y<hz;vec2 q=p;
  if(wet){q.y=2.*hz-p.y;q.x+=(vn(vec2(p.x*7.,p.y*90.))-.5)*.04*(hz-p.y)*8.;}
  vec3 c=mix(vec3(.20,.13,.20),vec3(.012,.02,.055),pow(clamp((q.y-hz)*1.5,0.,1.),.6));
  float ridge=hz+.10+.17*fbm(vec2(q.x*1.7+seed,1.),6)+.10*smoothstep(-.8,.5,q.x);
  if(q.y<ridge)c=vec3(.018,.02,.032);
  float blur=var>.5?1.:0.;
  for(int L=0;L<3;L++){float fl=float(L);float sc=mix(mix(34.,20.,fl*.5),11.-fl*2.,blur);vec2 g=q*sc,i=floor(g);
    for(int y=-1;y<=1;y++)for(int x=-1;x<=1;x++){vec2 k=i+vec2(x,y),r=h22(k+fl*17.);vec2 w=(k+r)/sc;float up=(w.y-hz)/max(ridge-hz,.01);
      if(up>0.&&up<.92&&r.x<mix(.75,.12,up)){float dd=length(q-w);vec3 lc=r.y<.72?vec3(1.,.62,.26):r.y<.9?vec3(1.,.88,.68):vec3(.55,.75,1.);
        if(blur>.5)c+=lc*.22*smoothstep(.052,.046,dd)*(.7+.5*smoothstep(.02,.05,dd));
        else c+=lc*(.9*exp(-dd*dd*90000.)+.10*exp(-dd*70.))*(.4+.9*r.x);}}}
  if(wet)c=c*.62*vec3(.85,.92,1.)*smoothstep(.75,0.,hz-p.y)+vec3(.006,.012,.022);
  return c*1.5;
}
vec3 stars(vec2 uv){
  vec2 p=uv/zoom+vec2(cx,cy);vec3 c=mix(vec3(.10,.13,.22),vec3(.010,.016,.045),smoothstep(-.35,.5,p.y));
  float a=.75+h1(2.)*.4;vec2 r=mat2(cos(a),sin(a),-sin(a),cos(a))*p;float b=exp(-r.y*r.y*22.),cl=fbm(r*vec2(3.,6.)+seed,7);
  c+=b*(vec3(.34,.30,.42)*pow(cl,1.6)*1.5+vec3(.25,.12,.10)*pow(fbm(r*5.+3.,6),3.)*1.8)*smoothstep(.75,.3,fbm(r*vec2(4.,14.)+8.,5));
  for(int L=0;L<4;L++){float sc=40.+float(L)*50.;vec2 g=p*sc,i=floor(g);vec2 q=h22(i+float(L)*9.);float d=length(fract(g)-.2-.6*q);float m=pow(h2(i+3.3),mix(26.,9.,b));c+=mix(vec3(1.,.82,.66),vec3(.72,.84,1.),q.x)*m*smoothstep(.16,.0,d)*1.8;}
  float ridge=-.26+.20*fbm(vec2(p.x*1.4+seed,4.),6)+.012*fbm(vec2(p.x*60.,2.),3);
  if(p.y<ridge)c=vec3(.006,.009,.014)+vec3(.02,.016,.01)*smoothstep(.05,0.,ridge-p.y);
  return c*1.6;
}

vec3 tone(vec3 x){x*=scene<3.5?mix(.50,.62,smoothstep(.55,.85,tod)):.70;return clamp((x*(2.51*x+.03))/(x*(2.43*x+.59)+.14),0.,1.);}
void main(){
  vec2 f=gl_FragCoord.xy+off;vec3 c=vec3(0.);float al=0.;
  for(int i=0;i<4;i++){
    vec2 uv=(f+vec2(float(i&1),float(i>>1))*.5-.25-.5*R)/min(R.x,R.y);uv.x*=1.;
    vec3 k;
    if(scene<9.5)k=vec3(0.);
    if(scene<3.5)k=landscape(uv,who>-.5,var>1.5?1.:0.);
    else if(scene<4.5)k=flowers(uv);
    else if(scene<5.5)k=street(uv);
    else if(scene<6.5)k=lunch(uv);
    else if(scene<7.5)k=night(uv);
    else k=stars(uv);
    if(layer>.5&&k.x<0.)continue;
    al+=.25;c+=tone(k);
  }
  if(al==0.){o=vec4(0.);return;}
  c/=4.*al;
  c=pow(c,vec3(.4545));
  c=mix(c,c*c*(3.-2.*c),.35);
  float l=dot(c,vec3(.3,.6,.1));c=mix(vec3(l),c,1.08);
  vec2 v=(f-.5*R)/R;c*=1.-.45*dot(v,v);
  c+=(fract(sin(dot(f,vec2(12.9898,78.233)))*43758.5453)-.5)*.022;
  o=vec4(clamp(c,0.,1.)*al,al);
}
