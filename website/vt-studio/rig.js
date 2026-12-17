// VA Toolkit | CV1 optical bench. All measurements are illustrative model units.
// Shared mesh builder: bevels are geometry, not a painted texture. No remote assets.
const TAU=Math.PI*2, I=[1,0,0], J=[0,1,0], K=[0,0,1], ZERO=[0,0,0];
const add=(a,b)=>[a[0]+b[0],a[1]+b[1],a[2]+b[2]];
const sub=(a,b)=>[a[0]-b[0],a[1]-b[1],a[2]-b[2]];
const mul=(a,t)=>[a[0]*t,a[1]*t,a[2]*t];
const dot=(a,b)=>a[0]*b[0]+a[1]*b[1]+a[2]*b[2];
const cross=(a,b)=>[a[1]*b[2]-a[2]*b[1],a[2]*b[0]-a[0]*b[2],a[0]*b[1]-a[1]*b[0]];
const unit=a=>mul(a,1/(Math.hypot(...a)||1));
const clamp=(x,a,b)=>Math.max(a,Math.min(b,x));
const polar=(t,r)=>[Math.cos(t)*r,0,Math.sin(t)*r];

function bench(){
  // position, normal, material (sRGB + finish), disassembly vector
  const stride=13;
  let buffer=new Float32Array(stride*105000), used=0, shift=ZERO;
  const endpoints=[0], envelope=[];
  const end=()=>endpoints.push(used/stride);
  const group=(x=0,y=0,z=0)=>{shift=[x,y,z]};
  function bound(x,y,z,w,h,d){
    for(let i=0;i<8;i++) envelope.push([[x+(i&1?1:-1)*w/2,y+(i&2?1:-1)*h/2,z+(i&4?1:-1)*d/2],shift]);
  }
  function v(p,n,c,offset=shift){
    if(used+stride>buffer.length){let next=new Float32Array(buffer.length*2);next.set(buffer);buffer=next}
    buffer[used++]=p[0];buffer[used++]=p[1];buffer[used++]=p[2];
    buffer[used++]=n[0];buffer[used++]=n[1];buffer[used++]=n[2];
    buffer[used++]=c[0];buffer[used++]=c[1];buffer[used++]=c[2];buffer[used++]=c[3];
    buffer[used++]=offset[0];buffer[used++]=offset[1];buffer[used++]=offset[2];
  }
  function tri(a,b,c,n,m){v(a,n,m);v(b,n,m);v(c,n,m)}
  function quad(a,b,c,d,n,m){tri(a,b,c,n,m);tri(a,c,d,n,m)}
  function line(a,b,m,final=shift){v(a,J,m);v(b,J,m,final)}
  const signs=[-1,1];
  // A fully chamfered block with twelve edges and eight clipped corners.
  function box(x,y,z,w,h,d,m,bevel=0,rz=0){
    const half=[w/2,h/2,d/2], rad=Math.min(bevel,...half.map(t=>t*.96));
    const sn=Math.sin(rz), cs=Math.cos(rz);
    const orient=a=>[cs*a[0]-sn*a[1],sn*a[0]+cs*a[1],a[2]];
    const pt=(a,b,c,k)=>add([x,y,z],orient([a*(half[0]-(k===0?0:rad)),b*(half[1]-(k===1?0:rad)),c*(half[2]-(k===2?0:rad))]));
    const axes=[I,J,K];
    for(let k=0;k<3;k++){
      let u=(k+1)%3,t=(k+2)%3;
      for(const s of signs){
        const xyz=[0,0,0];xyz[k]=s;
        function corner(a,b,i=k){xyz[u]=a;xyz[t]=b;return pt(...xyz,i)}
        quad(corner(-1,-1),corner(1,-1),corner(1,1),corner(-1,1),orient(mul(axes[k],s)),m);
        if(rad)for(const a of signs){
          quad(corner(a,-1),corner(a,1),corner(a,1,u),corner(a,-1,u),
            orient(unit(add(mul(axes[k],s),mul(axes[u],a)))),m);
        }
      }
    }
    if(rad)for(const a of signs)for(const b of signs)for(const c of signs)
      tri(pt(a,b,c,0),pt(a,b,c,1),pt(a,b,c,2),orient(unit([a,b,c])),m);
  }
  function tube(p,q,r,m,count=20,r2=r,caps=true,facet=false){
    const dir=unit(sub(q,p)),u=unit(cross(dir,Math.abs(dir[1])<.9?J:K)),t=cross(dir,u);
    const slope=(r-r2)/(Math.hypot(...sub(q,p))||1);
    let a,b,n;
    for(let i=0;i<=count;i++){
      const theta=i*TAU/count, f=add(mul(u,Math.cos(theta)),mul(t,Math.sin(theta)));
      const c=add(p,mul(f,r)),d=add(q,mul(f,r2)),o=unit(add(f,mul(dir,slope)));
      if(i){
        const n0=facet?unit(add(n,o)):n,n1=facet?n0:o;
        v(a,n0,m);v(b,n0,m);v(d,n1,m);v(d,n1,m);v(c,n1,m);v(a,n0,m);
        if(caps){tri(p,a,c,mul(dir,-1),m);tri(q,b,d,dir,m)}
      }
      a=c;b=d;n=o;
    }
  }
  const alongY=(x,y,z,h,r,m,n=20,r2=r)=>tube([x,y-h/2,z],[x,y+h/2,z],r,m,n,r2);
  const alongZ=(x,y,z,d,r,m,n=20)=>tube([x,y,z-d/2],[x,y,z+d/2],r,m,n);
  function screw(x,y,z,s,side=1){
    alongZ(x,y,z,s*.36,s,chrome,12);
    tube([x,y,z+side*s*.17],[x,y,z+side*s*.22],s*.51,hole,6,s*.51,true,true);
  }
  // Bending service leads with continuous tangent frames.
  function lead(points,r,m){
    let last,normal=K;
    for(let j=0;j<points.length-1;j++){
      const a=points[Math.max(0,j-1)], b=points[j],c=points[j+1],d=points[Math.min(j+2,points.length-1)];
      for(let i=j?1:0;i<=6;i++){
        const t=i/6,l=t*t,f=t*l;
        const p=b.map((x,k)=>.5*(2*x+(-a[k]+c[k])*t+(2*a[k]-5*x+4*c[k]-d[k])*l+(-a[k]+3*x-3*c[k]+d[k])*f));
        if(last){
          const dir=unit(sub(p,last.p));
          let u=unit(cross(dir,normal));
          if(Math.hypot(...u)<.1)u=unit(cross(dir,I));
          normal=cross(u,dir);
          const ring=(center)=>Array.from({length:9},(_,h)=>{
            const d=add(mul(u,Math.cos(h*TAU/8)),mul(normal,Math.sin(h*TAU/8)));
            return [add(center,mul(d,r)),d];
          });
          const src=last.ring||ring(last.p),dst=ring(p);
          for(let k=0;k<8;k++){
            for(const pair of [src[k],dst[k],dst[k+1],dst[k+1],src[k+1],src[k]])v(pair[0],pair[1],m);
          }
          last={p,ring:dst};
        }else last={p};
      }
    }
  }
  const ink=[.045,.055,.072,.22], rubber=[.075,.082,.095,.035], hole=[.018,.023,.03,0],
    anod=[.155,.178,.205,.45], dark=[.236,.255,.28,.53], gun=[.32,.355,.397,.57],
    frame=[.487,.52,.566,.63], alu=[.632,.665,.70,.7],chrome=[.772,.823,.87,.94],
    ivory=[.90,.948,.977,.29], lime=[.843,1,.325,1], amber=[1,.59,.124,1],
    mint=[.77,.985,.50,.27], milk=[.934,.977,1,1], grey=[.54,.58,.61,.12],belt=[.082,.099,.122,2],
    target=[.468,.502,.545,3],darkmark=[.066,.081,.099,.04];
  // Contact shadow on the virtual ground.
  group();quad([-7.2,-.95,-3.7],[7.2,-.95,-3.7],[7.2,-.95,3.7],[-7.2,-.95,3.7],J,[0,0,0,7]);
  end();

  // Satin conveyor rails, T-slots, endcaps & rubber levelling shoes.
  for(const s of signs){
    group(0,-.18,s*.85);
    const z=1.34*s;
    bound(0,-.36,z,10.64,.62,.34);
    box(0,-.325,z,10.54,.54,.26,frame,.046);
    box(0,-.295,z+s*.13,10.43,.139,.017,ink);
    box(0,-.302,z+s*.143,10.38,.051,.012,dark);
    box(0,-.245,z+s*.148,10.39,.018,.025,chrome);
    box(0,-.38,z+s*.143,10.4,.025,.026,alu);
    box(0,-.481,z+s*.135,10.35,.069,.015,gun);
    box(0,-.065,z,10.38,.026,.098,dark);
    for(let i=-8;i<=8;i++){
      if(i%4===0)screw(i*.577,-.298,z+s*.167,.052,s);
      else box(i*.577,-.123,z+s*.138,.083,.018,.025,chrome);
    }
    for(const e of signs){
      box(5.19*e,-.316,z,.258,.54,.30,anod,.041);
      alongZ(4.907*e,-.309,z+s*.168,.10,.202,dark);
      alongZ(4.907*e,-.309,z+s*.229,.048,.139,chrome);
      alongZ(4.907*e,-.309,z+s*.26,.028,.096,ink);
      screw(4.907*e,-.309,z+s*.287,.062,s);
      group(e*.18,-.27,s*.85);
      bound(e*4.25,-.76,z,.59,.36,.54);
      box(e*4.25,-.58,z,.51,.126,.42,gun,.033);
      alongY(e*4.25,-.712,z,.216,.102,chrome,12);
      alongY(e*4.25,-.711,z,.09,.17,dark,6);
      alongY(e*4.25,-.864,z,.098,.247,rubber);
      alongY(e*4.25,-.817,z,.05,.24,frame);
      group(0,-.18,s*.85);
    }
  }
  // Drive and idler drums are separate from the black carrier belts.
  for(const e of signs){
    group(e*.86,-.03,0);
    bound(e*4.907,-.308,0,.767,.767,2.6);
    alongZ(4.907*e,-.308,0,2.47,.378,gun,40);
    alongZ(4.907*e,-.308,0,2.02,.386,anod,40);
    for(const s of signs){
      alongZ(4.907*e,-.308,s*1.109,.188,.386,chrome,36);
      alongZ(4.907*e,-.308,s*1.125,.096,.39,anod,36);
      alongZ(4.907*e,-.308,s*1.191,.016,.396,lime,36);
      alongZ(4.907*e,-.308,s*1.246,.16,.11,chrome,14);
    }
    for(let i=-4;i<=4;i++)alongZ(e*4.907,-.308,i*.2,.012,.389,ink,26);
    for(const a of signs){
      alongZ(e*4.907,-.308,a*1.239,.016,.283,dark,20);
      alongZ(e*4.907,-.308,a*1.253,.019,.239,ink,20);
      alongZ(e*4.907,-.308,a*1.263,.017,.203,frame,18);
      alongZ(e*4.907,-.308,a*1.286,.031,.151,dark,16);
    }
    group(e*.44,.03,0);
    box(e*3.25,-.068,0,3.21,.26,2.44,belt,.043);
    box(e*3.25,-.562,0,3.34,.114,2.37,rubber,.021);
    for(const s of signs){
      box(e*3.25,.065,s*1.09,3.183,.013,.025,dark);
      box(e*3.25,.065,s*1.13,3.183,.013,.042,frame);
      for(let i=0;i<20;i++)
        box(e*(1.755+i*.157),.067,s*.998,.014,.014,i%5===0?.115:.057,grey);
    }
    for(let i=0;i<3;i++)for(const sign of signs){
      const x=e*3.6+.26*i;
      const a=[x-.154,.071,sign*.25],b=[x+.05,.071,0];
      quad(a,b,add(b,[.071,0,0]),add(a,[.071,0,0]),J,i===1?mint:gun);
    }
  }
  // Backlight & calibration coupon. Finder marks are real raised geometry.
  group(0,-.63,0);
  bound(0,-.327,0,3.36,.56,2.7);
  box(0,-.324,0,3.35,.41,2.51,anod,.092);
  box(0,-.116,0,3.24,.129,2.41,alu,.031);
  box(0,-.044,0,3.1,.086,2.32,milk,.025);
  for(let j=-6;j<=6;j++)box(j*.218,-.306,1.251,.126,.177,.027,gun,.012);
  group(0,.452,0);
  box(0,.036,0,3.281,.115,2.373,darkmark,.04);
  box(0,.096,0,3.181,.032,2.263,target);
  for(const s of signs)for(const e of signs){
    const x=1.305*s,z=.827*e;
    box(x,.12,z,.296,.014,.296,darkmark);
    box(x,.129,z,.202,.009,.202,ivory);
    box(x,.134,z,.103,.01,.103,darkmark);
    box(x+s*.208,.123,z,.026,.017,.433,mint);
    box(x,.123,z+e*.209,.433,.017,.026,mint);
  }
  for(let i=0;i<8;i++)for(let j=0;j<5;j++){
    if((i+j)%2)box((i-3.5)*.147,.118,(j-2)*.147,.147,.012,.147,ink);
  }
  for(const s of signs){
    for(let k=0;k<3;k++){
      const x=s*(.83+.165*k);
      alongY(x,.12,0,.012,.068,darkmark,14);
      alongY(x,.128,0,.01,.036,ivory,14);
    }
    box(0,.12,.77*s,1.51,.013,.028,darkmark);
    for(let i=-9;i<=9;i++)box(i*.078,.126,.856*s,.014,.012,i%5===0?.138:.057,darkmark);
  }

  // A deliberately irregular speck, offset from the checker grid.
  const spot=[.812,.159,.466];
  const stain=[.035,.025,.017,.005];
  for(let i=0;i<18;i++){
    const pt=k=>{
      const t=k*TAU/18,r=.092+.014*Math.sin(t*5)+.008*Math.cos(t*7);
      return [spot[0]+Math.cos(t)*r,.14,spot[2]+Math.sin(t)*r*.81];
    };
    tri([spot[0],.14,spot[2]],pt(i),pt(i+1),J,stain);
  }
  alongY(.911,.13,.393,.009,.022,stain,7);
  alongY(.717,.13,.501,.009,.017,stain,6);

  // Rear t-slot crosshead; twin posts and independently sliding light couplers.
  for(const s of signs){
    group(s*1.17,0,-.81);
    const x=s*2.38;
    bound(x,1.74,-1.64,.615,4.07,.67);
    box(x,1.651,-1.638,.433,4.069,.383,frame,.037);
    box(x,3.706,-1.638,.445,.083,.397,anod,.021);
    box(x,1.658,-1.442,.112,3.982,.018,hole);
    box(x,1.658,-1.43,.036,3.982,.011,gun);
    box(x,1.658,-1.836,.118,3.982,.019,ink);
    box(x,1.658,-1.844,.047,3.982,.014,gun);
    for(const a of signs){
      box(x+.114*a,1.658,-1.437,.047,3.985,.019,alu);
      box(x+.213*a,1.658,-1.639,.019,3.971,.103,ink);
      box(x+.219*a,1.658,-1.635,.017,3.971,.039,gun);
    }
    box(x,-.121,-1.554,.724,.678,.658,dark,.047);
    box(x,.216,-1.553,.786,.092,.693,chrome,.024);
    box(x,.375,-1.622,.617,.304,.534,anod,.043);
    for(const a of signs){
      screw(x+.192*a,.358,-1.34,.072);
      screw(x+.235*a,-.171,-1.208,.072);
    }
    box(x,3.289,-1.428,.584,.86,.53,anod,.059);
    box(x,3.281,-1.834,.572,.574,.212,gun,.041);
    for(const a of signs){
      screw(x+.144*a,3.589,-1.15,.062);
      screw(x+.144*a,3.414,-1.95,.057,-1);
      screw(x+.144*a,3.148,-1.95,.057,-1);
      screw(x+.222*a,-.137,-1.897,.058,-1);
    }
    // Indexed graduated strip on the upright.
    for(let i=0;i<18;i++)box(x-.127*s,.66+.12*i,-1.419,i%4===0?.114:.049,.015,.01,ink);
    box(x,1.699,-1.398,.766,.484,.624,dark,.054);
    box(x,1.71,-1.072,.719,.357,.054,frame,.019);
    box(x,1.895,-1.065,.73,.028,.041,lime);
    for(const a of signs){
      const px=x+a*.197;
      alongZ(px,1.715,-1.025,.111,.129,gun,16);
      alongZ(px,1.715,.122,2.35,.073,chrome,16);
      alongZ(px,1.715,1.287,.096,.083,dark,14);
    }
    // Bar normal is aimed down and in at 30 degrees to the sample plane.
    group(s*1.79,.36,.405);
    const tx=2.136*s,ty=1.399,tilt=-s*Math.PI/3;
    const bar=(a,b,z,w,h,d,m,bev=0)=>box(tx+.5*a-Math.sin(tilt)*b,ty+Math.sin(tilt)*a+.5*b,z,w,h,d,m,bev,tilt);
    bound(tx,ty,0,.995,1.162,2.67);
    bar(0,0,0,.922,.355,2.425,anod,.054);
    bar(0,-.18,0,.84,.057,2.366,frame,.024);
    bar(0,-.22,0,.71,.043,2.24,milk,.008);
    for(let i=-2;i<=2;i++)bar(i*.145,-.247,0,.043,.017,2.18,ivory);
    for(let i=-3;i<=3;i++)bar(i*.118,.178,0,.048,.089,2.291,gun,.011);
    for(const e of signs){
      bar(e*.423,-.058,0,.073,.308,2.398,alu,.018);
      bar(e*.427,-.19,0,.035,.039,2.314,lime);
      bar(0,0,1.208*e,.939,.437,.128,ink,.028);
      for(const a of signs)screw(tx+.168*a,ty+Math.sin(tilt)*.334*a,e*1.279,.049,e);
      bar(0,.338,e*.94,.311,.42,.169,dark,.025);
      box(x,1.699,e*.94,.596,.246,.19,anod,.052);
    }
    alongZ(tx,ty,1.287,.115,.13,frame,18);
    alongZ(tx,ty,1.348,.036,.094,dark,12);
    screw(tx,ty,1.381,.061);
    // Angle witness mark.
    bar(-.246*s,0,1.283,.051,.27,.021,lime);
    group(s*1.15,.19,-.52);
    lead([[x+s*.205,1.83,-1.225],[x+s*.434,1.917,-1.361],[x+s*.589,1.428,-1.733],
      [x+s*.61,.807,-1.795],[x+s*.374,.518,-1.657],[x+s*.246,.327,-1.488]],.043,rubber);
  }
  group(0,.725,-1.167);
  bound(0,3.263,-1.318,6.048,.555,.54);
  box(0,3.267,-1.308,5.91,.48,.418,alu,.039);
  box(0,3.27,-1.095,5.817,.117,.027,ink);
  box(0,3.266,-1.079,5.804,.047,.017,gun);
  box(0,3.122,-1.091,5.805,.031,.019,gun);
  box(0,3.404,-1.093,5.805,.022,.019,chrome);
  box(0,3.502,-1.334,5.812,.018,.094,gun);
  box(0,3.27,-1.517,5.823,.121,.02,ink);
  box(0,3.267,-1.528,5.791,.052,.014,gun);
  box(0,3.397,-1.517,5.811,.031,.014,chrome);
  box(0,3.122,-1.517,5.811,.031,.014,gun);
  box(0,3.267,-1.538,.928,.432,.099,anod,.028);
  box(0,3.267,-1.592,.704,.271,.013,ink);
  for(let i=0;i<16;i++)box(-.24+i*.032,3.265,-1.605,[.014,.019,.008][i%3],.16,.018,alu);
  for(const s of signs){
    box(2.964*s,3.264,-1.31,.194,.488,.455,anod,.038);
    for(const k of [1.18,1.98,2.334,2.663])screw(s*k,3.266,-1.05,.058);
    for(const k of [.665,1.611])screw(s*k,3.266,-1.539,.059,-1);
    for(let i=0;i<9;i++)box(s*(.907+.116*i),3.429,-1.082,.022,i%4===0?.127:.063,.011,ink);
  }
  // Floating carriage, slide and camera mounting plate.
  group(0,.86,-.74);
  box(0,3.248,-1.005,1.268,.796,.294,anod,.063);
  box(0,3.264,-.712,.673,.353,.773,gun,.047);
  box(0,3.268,-.422,1.103,.955,.212,frame,.039);
  for(const s of signs){
    box(.481*s,3.237,-.936,.127,.814,.274,alu,.032);
    for(const e of signs)screw(.476*s,3.235+e*.284,-.783,.055);
  }
  // Aluminium camera body, machined fins, signal status LEDs and VA faceplate.
  group(0,1.241,.063);
  bound(0,3.492,.079,1.193,1.485,1.131);
  box(0,3.436,.082,1.001,1.111,.927,gun,.075);
  box(0,3.477,.526,1.011,.99,.157,ink,.041);
  box(0,3.501,.61,.856,.797,.043,anod,.04);
  box(0,3.78,.638,.836,.038,.018,lime);
  box(0,3.051,.605,.831,.028,.029,chrome);
  for(const s of signs){
    box(.503*s,3.445,.093,.083,1.025,.812,dark,.024);
    for(let j=0;j<8;j++)
      box(.549*s,3.439,-.227+j*.092,.099,.869,.044,frame,.012);
    for(const e of signs)screw(s*.42,3.488+e*.402,.612,.035);
  }
  for(const z of [-.154,.322])box(0,3.984,z,.936,.052,.124,alu,.014);
  // Stencilled VA ligature; no texture or font dependency.
  function stripe(x0,y0,x1,y1,width,m){
    const dx=x1-x0,dy=y1-y0,len=Math.hypot(dx,dy),p=[-dy/len*width/2,dx/len*width/2,0],a=[x0,y0,.64],b=[x1,y1,.64];
    quad(sub(a,p),sub(b,p),add(b,p),add(a,p),K,m);
  }
  stripe(-.314,3.597,-.174,3.336,.065,ivory);stripe(-.174,3.336,-.036,3.597,.065,ivory);
  stripe(-.024,3.336,.116,3.597,.065,lime);stripe(.116,3.597,.256,3.336,.065,lime);
  stripe(.089,3.406,.221,3.406,.041,lime);
  for(let j=0;j<3;j++)alongZ(.145+j*.085,3.207,.637,.018,.025,[lime,milk,amber][j],12);
  for(let j=0;j<5;j++)box(-.271+.049*j,3.207,.638,.026,.069,.018,alu);
  // M12 connectors, strain relief and harness.
  for(const s of signs){
    const x=s*.236;
    alongY(x,4.027,.019,.118,.151,alu,6);
    alongY(x,4.113,.019,.088,.116,chrome);
    alongY(x,4.176,.019,.137,.099,ink,14);
    for(let i=0;i<3;i++)alongY(x,4.228+.045*i,.022,.026,.086,dark,14);
  }
  bound(.08,4.543,-.436,1.715,.513,1.026);
  lead([[-.236,4.278,.019],[-.261,4.531,-.007],[-.453,4.707,-.148],[-.853,4.712,-.47],[-1.111,4.467,-.859],[-1.165,3.932,-1.133],[-1.377,3.55,-1.325]],.056,anod);
  lead([[.236,4.278,.019],[.287,4.522,-.013],[.559,4.648,-.271],[.834,4.51,-.613],[1.053,4.04,-.963],[1.341,3.535,-1.32]],.043,gun);
  alongY(-.236,4.337,.019,.051,.069,lime,12);

  // Photo lens. Groups separate optically: C mount > focus > iris > front cell.
  const ring=(y,h,r,m,rr=r)=>alongY(0,y,.098,h,r,m,36,rr);
  group(0,.98,.048);
  box(0,2.897,.09,.997,.122,.934,alu,.035);
  ring(2.809,.087,.467,ink);ring(2.748,.046,.421,chrome);ring(2.698,.082,.392,gun);
  function glass(y,r){
    ring(y+.003,.008,r,ink);
    ring(y+.008,.008,r*.88,chrome);
    ring(y+.013,.008,r*.845,hole);
    ring(y+.017,.008,r*.70,[.063,.093,.153,.54]);
    ring(y+.021,.008,r*.575,[.027,.067,.07,.45]);
    ring(y+.025,.008,r*.398,hole);
    alongY(-r*.32,y+.029,.098-r*.21,.008,r*.083,[.431,.593,.676,.6],10);
  }
  group(0,.622,.028);
  glass(2.685,.347);
  ring(2.595,.187,.418,anod,.385);ring(2.666,.039,.43,chrome);
  ring(2.539,.021,.434,amber);ring(2.494,.052,.446,hole);
  ring(2.371,.205,.456,ink);
  for(let i=0;i<44;i++){
    const d=polar(i*TAU/44,.455);
    alongY(d[0],2.368,d[2]+.098,.164,.023,i%4?dark:gun,6);
  }
  ring(2.263,.036,.473,frame);ring(2.232,.028,.461,ink);
  group(0,.146,0);
  glass(2.224,.391);
  ring(2.147,.153,.456,anod);ring(2.188,.024,.461,lime);
  for(let i=0;i<36;i++){
    const a=polar(i*TAU/36,.459);
    alongY(a[0],2.125,a[2]+.098,i%4?.032:.072,.01,i%4?frame:ivory,5);
  }
  ring(2.046,.079,.474,ink);ring(2.009,.031,.454,gun);
  group(0,-.185,0);
  glass(1.984,.391);
  ring(1.918,.131,.474,anod,.438);ring(1.85,.036,.486,chrome);
  ring(1.817,.053,.483,hole);ring(1.789,.017,.397,dark);
  ring(1.782,.022,.357,[.104,.215,.246,.89]);
  ring(1.766,.021,.277,[.081,.164,.223,.92],.30);
  ring(1.756,.01,.167,[.13,.25,.21,.95]);
  end();

  // Translucent optical volume; sweep is attached to the axis in the vertex shader.
  group();
  const laser=[.69,1,.25,4], bloom=[.75,1,.29,5], beam=[.686,.996,.24,6];
  const y0=.147,y1=1.763;
  quad([0,y0,-1.03],[0,y0,1.03],[0,y1,.18],[0,y1,.016],J,laser);
  quad([-.36,y0,-1.059],[.36,y0,-1.059],[.36,y0,1.059],[-.36,y0,1.059],J,bloom);
  for(const s of signs){
    quad([1.538*s,y0,-1.092],[1.538*s,y0,1.092],[.155*s,y1,.222],[.155*s,y1,-.026],K,beam);
    quad([-1.538,y0,1.092*s],[1.538,y0,1.092*s],[.155,y1,.098+s*.124],[-.155,y1,.098+s*.124],K,beam);
  }
  // Offset light pools.
  for(const s of signs)quad([s*2.16,.171,-1.133],[s*.36,.171,-1.133],[s*.36,.171,1.133],[s*2.16,.171,1.133],J,[.84,.878,1,11]);
  // A small object-space bracket tracks the sample defect. The NG tag
  // and metrology marks use camera-facing quads for readable glyphs.
  const lock=[1,.548,.046,12], roi=[.81,1,.291,13];
  for(const x of signs)for(const z of signs){
    box(spot[0]+x*.202,.172,spot[2]+z*.126,.026,.021,.155,lock);
    box(spot[0]+x*.133,.172,spot[2]+z*.192,.16,.021,.026,lock);
    box(x*.987,.167,z*.761,.03,.022,.353,roi);
    box(x*.809,.167,z*.927,.383,.022,.028,roi);
  }
  const font={
    N:['10001','11001','11001','10101','10011','10011','10001'],
    G:['01111','10000','10000','10111','10001','10001','01110'],
    R:['11110','10001','10001','11110','10100','10010','10001'],
    O:['01110','10001','10001','10001','10001','10001','01110'],
    I:['11111','00100','00100','00100','00100','00100','11111'],
    3:['11110','00001','00001','01110','00001','00001','11110'],
    0:['01110','10001','10001','10001','10001','10001','01110'],
    '°':['01110','01010','01110','00000','00000','00000','00000']
  };
  function badge(p,x,y,label,s,m,tail=false){
    const w=(label.length*6+3)*s,h=s*10;
    function rectangle(a,b,c,d,col){
      for(const [u,vv] of [[a,b],[a,c],[d,c],[a,b],[d,c],[d,b]])v(p,[u,vv,0],col);
    }
    if(tail){
      rectangle(.15,.095,y,.165,m);
      rectangle(.15,y-.022,y,x-w*.5+.014,m);
    }
    rectangle(x-w*.5,y-h*.5,y+h*.5,x+w*.5,m);
    const fg=[.045,.065,.092,m[3]];
    for(let j=0;j<label.length;j++)font[label[j]].forEach((row,i)=>{
      for(let k=0;k<row.length;k++){
        if(row[k]!=='1')continue;
        const a=x-w*.5+(2+j*6+k)*s,b=y+(2.5-i)*s;
        rectangle(a,b,b+s*1.092,a+s*1.113,fg);
      }
    });
  }
  badge(spot,.439,.559,'NG',.029,[1,.605,.101,14],true);
  badge([0,.202,1.642],0,-.088,'ROI',.027,[.811,1,.263,15]);
  for(const s of signs)badge([s*1.175,1.221,0],0,.307,'30°',.023,[1,.667,.207,15]);
  end();

  const measure=[.824,1,.328,8],mech=[.693,.786,.913,9],guide=[.612,.966,.285,10],
    scale=[.685,.753,.827,8],axis=[.995,.645,.181,8],sweep=[.707,1,.253,4];
  for(const s of signs){
    line([0,y0,s*1.03],[0,y1,.098+s*.082],sweep);
    for(const t of signs){
      line([1.538*s,.149,t*1.092],[.155*s,y1,.098+t*.124],guide);
      line([1.538*s,.153,t*1.092],[1.538*s,.153,t*.772],guide);
      line([1.538*s,.153,t*1.092],[1.22*s,.153,t*1.092],guide);
    }
  }
  line([0,.151,-1.053],[0,.151,1.053],sweep);
  for(const x of signs)for(const z of signs){
    line([x*.991,.177,z*.933],[x*.991,.177,0],measure);
    line([x*.991,.177,z*.933],[0,.177,z*.933],measure);
  }

  // Measurement mode: engineering witness lines for the coupon, focal axis and bars.
  function dimension(a,b,n,material=measure){
    const d=unit(sub(b,a));
    line(a,b,material);
    for(const sign of signs){
      const c=sign===-1?a:b;
      line(add(c,mul(n,.116)),sub(c,mul(n,.116)),material);
      for(const s of signs)line(c,add(sub(c,mul(d,sign*.118)),mul(n,s*.062)),material);
    }
  }
  dimension([-1.59,.211,1.804],[1.59,.211,1.804],K);
  dimension([1.899,.216,-1.13],[1.899,.216,1.13],I);
  dimension([-.811,.148,.441],[-.811,1.754,.441],I,axis);
  line([0,.164,0],[0,1.763,.098],axis);
  for(const s of signs){
    line([s*1.59,.198,1.078],[s*1.59,.198,1.971],scale);
    line([1.542,.203,s*1.13],[2.034,.203,s*1.13],scale);
    line([s*2.136,1.399,0],[0,.165,0],measure);
    line([s*2.136,1.399,0],[s*.82,1.399,0],scale);
    for(let i=0;i<16;i++){
      const k=i/16*Math.PI/6,h=(i+1)/16*Math.PI/6;
      line([s*(2.136-.70*Math.cos(k)),1.399-.70*Math.sin(k),0],
        [s*(2.136-.70*Math.cos(h)),1.399-.70*Math.sin(h),0],axis);
    }
    for(const z of signs){
      line([s*1.585,.186,z*1.122],[s*1.585,.186,z*.845],measure);
      line([s*1.585,.186,z*1.122],[s*1.274,.186,z*1.122],measure);
    }
  }
  for(let i=-10;i<=10;i++)line([i*.141,.195,1.728],[i*.141,.195,i%5===0?1.612:1.663],scale);
  for(let i=0;i<64;i++)if(i%8<6)line(add([0,.169,0],polar(i*TAU/64,.77)),add([0,.169,0],polar((i+1)*TAU/64,.77)),measure);

  // Exploded guides stay anchored in the static frame as parts move.
  function dashed(a,delta){
    for(let j=0;j<12;j++){
      shift=mul(delta,j/12);line(a,a,mech,mul(delta,(j+.52)/12));
    }
  }
  for(const s of signs){
    dashed([2.136*s,1.399,0],[s*1.79,.36,.405]);
    dashed([4.907*s,-.308,0],[s*.86,-.03,0]);
    dashed([s*2.38,3.289,-1.428],[s*1.17,0,-.81]);
    for(const t of signs)dashed([s*4.15,-.306,t*1.34],[0,-.18,t*.85]);
  }
  dashed([0,.11,0],[0,.452,0]);dashed([0,1.757,.095],[0,1.41,.115]);
  group();end();
  return {data:buffer.subarray(0,used),endpoints,envelope};
}

const vertex=`
precision highp float;
attribute vec3 aPos,aNormal,aExplode;
attribute vec4 aSurface;
uniform vec3 uRight,uUp,uEye;
uniform vec4 uFit,uState;
varying vec3 vPos,vNormal;
varying vec4 vSurf;
void main(){
  vPos=aPos;
  vNormal=aNormal;
  vSurf=aSurface;
  // The outer frame clears first; lens cells then separate on the optical axis.
  float stagger=clamp(abs(aExplode.z)*.42+abs(aExplode.x)*.38-.24+.09*aExplode.y,-.27,.55);
  float spread=uState.x+stagger*uState.x*(1.-uState.x);
  vec3 p=aPos+aExplode*spread;
  if(aSurface.a>3.5 && aSurface.a<5.5){
    p.x+=uState.z*clamp((1.763-p.y)/1.616,0.0,1.0);
  }
  if(aSurface.a>13.5){
    float size=1.+.48*(1.-smoothstep(1.17,1.9,uFit.w/uFit.z));
    p+=(uRight*aNormal.x+uUp*aNormal.y)*size;
  }
  p.y-=1.7;
  float depth=dot(p,uEye);
  float w=1.0-depth/34.0;
  vec2 center=vec2(dot(p,uRight),dot(p,uUp))-uFit.xy*w;
  gl_Position=vec4(center*uFit.zw,-depth*.082,w);
}`;

const fragment=`
#ifdef GL_FRAGMENT_PRECISION_HIGH
precision highp float;
#else
precision mediump float;
#endif
varying vec3 vPos,vNormal;
varying vec4 vSurf;
uniform vec3 uEye;
uniform vec4 uState;
float band(float d,float w){return 1.0-smoothstep(.0,w,abs(d));}
float cells(float x,float stepSize,float width){
  return band((fract(x/stepSize+.5)-.5)*stepSize,width);
}
void main(){
  float material=vSurf.a, opened=uState.x, dim=uState.y;
  float beamOn=(1.0-smoothstep(0.,.38,opened))*(1.0-dim);
  vec3 p=vPos, base=vSurf.rgb;
  if(material>3.5){
    float alpha=1.0;
    if(material<4.5){
      float height=clamp((p.y-.147)/1.616,0.,1.);
      float rim=band(abs(p.z-.098*height)-(1.03-.948*height),.035);
      alpha=(.076+.23*height+.18*rim+.18*band(p.y-.147,.12))*beamOn;
    }else if(material<5.5){
      float k=abs(p.x);
      alpha=(.185*band(k,.36)+.44*band(k,.081)+.93*band(k,.028))*beamOn;
    }else if(material<6.5){
      float height=max(0.,p.y-.148);
      alpha=(.009+.064*height*height+.018*band(sin(height*23.),.1))*beamOn;
    }else if(material<7.5){
      float dist=length(vec2(max(0.,abs(p.x)-3.54)*.34,p.z*.33));
      alpha=.85*(1.-smoothstep(.025,1.02,dist));
    }else if(material<8.5){
      alpha=.99*dim;
    }else if(material<9.5){
      alpha=.81*opened;
    }else if(material<10.5){
      alpha=beamOn*(p.y<.155?.83:.24)+dim*.74;
    }else if(material<11.5){
      alpha=.141*band(abs(p.x)-1.51,.64)*band(p.z,1.15)*beamOn;
    }else if(material<12.5||abs(material-14.)<.5){
      alpha=beamOn*uState.w;
    }else {
      alpha=dim;
    }
    gl_FragColor=vec4(base,clamp(alpha,0.,1.));return;
  }
  if(abs(material-1.)<.02){gl_FragColor=vec4(base,1.);return;}
  vec3 n=normalize(vNormal);
  float finish=min(material,.99);
  if(material>2.5){
    finish=.19;
    float grid=max(cells(p.x,.146,.006),cells(p.z,.146,.006));
    base=mix(vec3(.654,.695,.739),vec3(.33,.40,.48),grid*.82);
    base-=.139*smoothstep(.77,1.5,abs(p.x));
    base=mix(base,vec3(.281,.32,.354)+grid*vec3(.246,.311,.171),dim);
    base+=vec3(.03,.065,.014)*dim*(1.-smoothstep(.974,1.011,abs(p.x)))*(1.-smoothstep(.916,.951,abs(p.z)));
  }else if(material>1.5){
    finish=.051;
    base+=.017*cos(192.*(p.x-p.z*.4))+.009*cos(120.*p.z);
    base*=1.-.51*smoothstep(.961,1.237,abs(p.z));
    base*=1.-.39*band(abs(p.x)-2.11,.768)*(1.-opened);
  }
  // Studio environment: broad overhead softbox, warm left card and cool rim.
  vec3 view=normalize(uEye-vec3(p.x,p.y-1.7,p.z)*.0294);
  vec3 r=reflect(-view,n);
  float key=max(0.,dot(n,vec3(-.453,.782,.424)));
  float fill=max(0.,dot(n,vec3(.811,.194,.548)));
  float top=max(0.,n.y);
  float rim=pow(max(0.,1.-abs(dot(n,view))),3.);
  float strip=band(r.y-.565+.174*r.x,.206);
  float card=band(r.x-.72+.15*r.z,.16);
  float horizon=band(r.y+.148,.144);
  vec3 reflection=vec3(.081,.106,.139)*(.6+max(0.,r.y));
  reflection+=vec3(.445,.496,.56)*strip+vec3(.343,.38,.449)*card;
  reflection+=vec3(.22,.223,.233)*horizon;
  reflection+=vec3(.473,.443,.384)*band(r.x+.63,.105)*smoothstep(-.5,.49,r.y);
  // Finite studio panels break up long planar faces. Warm/cool gradients
  // and a subtle brushed grain keep the silver frame distinct from chrome.
  float panel=p.x*.137+p.z*.083+p.y*.103+r.x*.61+r.z*.43;
  float spec=band(panel-.342,.249)+.83*band(panel+.556,.146)+.62*band(panel-.997,.079);
  reflection+=vec3(.315,.316,.332)*spec;
  reflection+=vec3(.086,.13,.166)*band(p.x*.21+p.y*.22+n.x+.34,.41);
  vec3 color=base*(.291+.62*key+.376*fill+.141*top);
  color*=.819+.237*band(panel-.347,.814)+.164*band(panel+.657,.379);
  color+=finish*reflection*(.377+.662*finish);
  color+=finish*.012*sin((p.y+.27*p.x+p.z*.098)*220.);
  color+=.075*vec3(.61,.761,1.)*band(p.x+1.,1.4)*smoothstep(.268,.949,finish);
  color+=rim*(.071+.122*finish)*vec3(.74,.847,1.);
  float shadow=(1.-opened)*(.14*band(p.x,2.41)*band(p.y,2.8)+.108*band(abs(p.z)-1.3,.336)*band(p.y-.015,.276));
  shadow+=(1.-opened)*(.24*band(abs(p.x)-2.35,.74)*band(p.y-1.5,.41)*band(p.z+1.32,.72)
       +.30*band(p.x,1.34)*band(p.y-3.366,.80)*band(p.z+1.03,.734));
  color*=1.-shadow;
  color+=vec3(.098,.119,.032)*beamOn*band(p.x-uState.z,.47)*band(p.y-.13,.94)*band(p.z,1.8);
  color+=vec3(.2,.25,.062)*pow(max(0.,-n.y),2.)*band(p.x,.91)*band(p.y-1.79,.48)*beamOn;
  // Soft highlight roll-off, preserving edge contrast and a neutral midtone.
  vec3 bright=max(vec3(0.),color-.74);
  color=min(color,vec3(.74))+.26*bright/(bright+.26);
  gl_FragColor=vec4(color,1.);
}`;

function compile(gl){
  function shader(type,source){
    const sh=gl.createShader(type);
    gl.shaderSource(sh,source);gl.compileShader(sh);
    if(!gl.getShaderParameter(sh,gl.COMPILE_STATUS)){
      const info=gl.getShaderInfoLog(sh);gl.deleteShader(sh);throw new Error(info);
    }
    return sh;
  }
  const program=gl.createProgram();
  const highp=gl.getShaderPrecisionFormat?.(gl.FRAGMENT_SHADER,gl.HIGH_FLOAT);
  const vertexSource=highp&&highp.precision===0?vertex.replace('precision highp float;', 'precision mediump float;'):vertex;
  const vs=shader(gl.VERTEX_SHADER,vertexSource),fs=shader(gl.FRAGMENT_SHADER,fragment);
  gl.attachShader(program,vs);gl.attachShader(program,fs);gl.linkProgram(program);
  gl.deleteShader(vs);gl.deleteShader(fs);
  if(!gl.getProgramParameter(program,gl.LINK_STATUS))throw new Error(gl.getProgramInfoLog(program));
  const {data,endpoints,envelope}=bench();
  const buffer=gl.createBuffer();
  gl.useProgram(program);gl.bindBuffer(gl.ARRAY_BUFFER,buffer);
  gl.bufferData(gl.ARRAY_BUFFER,data,gl.STATIC_DRAW);
  for(const [name,n,offset] of [['aPos',3,0],['aNormal',3,3],['aSurface',4,6],['aExplode',3,10]]){
    const loc=gl.getAttribLocation(program,name);
    gl.enableVertexAttribArray(loc);gl.vertexAttribPointer(loc,n,gl.FLOAT,false,52,offset*4);
  }
  const [right,up,eye,fit,state]=['uRight','uUp','uEye','uFit','uState'].map(k=>gl.getUniformLocation(program,k));
  gl.clearColor(0,0,0,0);
  gl.enable(gl.DEPTH_TEST);gl.depthFunc(gl.LEQUAL);
  gl.blendFuncSeparate(gl.SRC_ALPHA,gl.ONE_MINUS_SRC_ALPHA,gl.ONE,gl.ONE_MINUS_SRC_ALPHA);
  function draw(index,mode=gl.TRIANGLES){
    gl.drawArrays(mode,endpoints[index],endpoints[index+1]-endpoints[index]);
  }
  return function render(width,height,yaw,pitch,opened,dim,scan,detected=1,cssWidth=width){
    const cx=Math.cos(yaw),sx=Math.sin(yaw),cy=Math.cos(pitch),sy=Math.sin(pitch);
    const r=[cx,0,-sx],u=[-sx*sy,cy,-cx*sy],v=[sx*cy,sy,cx*cy];
    const aspect=width/height;
    // Fit transformed component envelopes, not a bounding sphere: a wide conveyor
    // still fills the canvas while the user turns it over a narrow phone screen.
    let x0=100,y0=100,x1=-100,y1=-100;
    for(const [p,d] of envelope){
      const x=p[0]+d[0]*opened,y=p[1]+d[1]*opened-1.7,z=p[2]+d[2]*opened;
      const w=1-(v[0]*x+v[1]*y+v[2]*z)/34;
      const X=(r[0]*x+r[2]*z)/w,Y=(u[0]*x+u[1]*y+u[2]*z)/w;
      x0=Math.min(x0,X);x1=Math.max(x1,X);y0=Math.min(y0,Y);y1=Math.max(y1,Y);
    }
    // The live panel has a two-line legend in its lower left corner. Reserve
    // its physical height at small breakpoints without wasting desktop space.
    const safe=clamp((1120-cssWidth)/360,0,1)*aspect/cssWidth;
    const scale=Math.min(1.916*aspect/(x1-x0),1.864*(1-58*safe)/(y1-y0));
    gl.viewport(0,0,width,height);
    gl.clear(gl.COLOR_BUFFER_BIT|gl.DEPTH_BUFFER_BIT);
    gl.uniform3fv(right,r);gl.uniform3fv(up,u);gl.uniform3fv(eye,v);
    gl.uniform4f(fit,(x1+x0)*.5,(y1+y0)*.5-34*safe/scale,scale/aspect,scale);
    gl.uniform4f(state,opened,dim,scan,detected);
    gl.depthMask(false);gl.enable(gl.BLEND);draw(0);
    gl.depthMask(true);gl.disable(gl.BLEND);draw(1);
    gl.depthMask(false);gl.enable(gl.BLEND);
    draw(3,gl.LINES);
    if(opened<.999)draw(2);
    gl.depthMask(true);
  };
}

export function createRig(canvas,{reduced=false}={}){
  let gl,render;
  try{
    gl=canvas.getContext('webgl',{alpha:true,antialias:true,depth:true,stencil:false,premultipliedAlpha:true,powerPreference:'low-power'});
    if(!gl){canvas.dataset.renderer='webgl-unavailable';return null}
    render=compile(gl);
    canvas.dataset.renderer='webgl';
  }catch(_){canvas.dataset.renderer='webgl-init-error';return null}
  const win=canvas.ownerDocument.defaultView;
  let mode='scan',paused=false,visible=true,lost=false,raf=0,last=0,clock=0;
  let opened=0,dim=0,yaw=0,pitch=0,aim=0,tilt=0,drag=null,dirty=true,needResize=true;
  let transition=null,phase=.918;
  let W=0,H=0,cssWidth=0,restored=false;
  const wake=()=>{
    dirty=true;
    if(!raf&&!lost&&visible)raf=win.requestAnimationFrame(frame);
  };
  const resize=()=>{needResize=true;wake()};
  function frame(now){
    raf=0;
    if(lost||!visible)return;
    const dt=last?clamp((now-last)*.001,0,.062):.016;
    last=now;
    if(needResize){
      const w=canvas.clientWidth,h=canvas.clientHeight;
      if(!w||!h){last=0;return}
      const ratio=Math.min(win.devicePixelRatio||1,2,Math.sqrt(1580000/(w*h)),2600/w,2200/h);
      W=Math.round(w*ratio);H=Math.round(h*ratio);cssWidth=w;
      if(canvas.width!==W)canvas.width=W;
      if(canvas.height!==H)canvas.height=H;
      needResize=false;
    }
    const play=!paused&&!reduced;
    if(play){clock+=dt;phase+=dt*1.408}
    const ex=mode==='explode'?1:0,me=mode==='measure'?1:0;
    if(transition&&play){
      transition.time+=dt;
      const t=Math.min(1,transition.time/.931);
      const blend=t*t*(3-2*t);
      opened=transition.from*(1-blend)+ex*blend;
      dim=transition.field*(1-blend)+me*blend;
      if(t===1)transition=null;
    }else if(!transition||reduced){
      transition=null;opened=ex;dim=me;
    }
    const ease=(a,b,dragging=false)=>{
      const t=Math.abs(a-b);
      return (!play||dragging||t<.0009)?b:a+(b-a)*(1-Math.exp(-dt*6.9));
    };
    yaw=ease(yaw,aim,!!drag);pitch=ease(pitch,tilt,!!drag);
    const shifting=opened!==ex||dim!==me||pitch!==tilt||yaw!==aim;
    const swing=.057*Math.sin(clock*.503)*(1-dim)*(1-opened);
    const narrow=clamp((1.49-W/H)*1.24,0,1);
    const arc=4*opened*(1-opened);
    const y=-.469+swing-.134*opened+.261*dim+yaw-.137*narrow-.145*arc;
    const p=clamp(.392+.045*opened+.312*dim+pitch+.095*narrow+.069*arc,.075,1.419);
    const scan=Math.sin(phase)*1.497,detected=clamp((Math.sin(phase-.575)+.011)*9,0,1);
    if(dirty||play)render(W,H,y,p,opened,dim,scan,detected,cssWidth);
    if(restored){
      restored=false;
      canvas.dispatchEvent(new win.Event('va:rigrestored'));
    }
    dirty=false;
    if(play&&(shifting||mode==='scan'))raf=win.requestAnimationFrame(frame);
    else last=0;
  }
  const resizeObserver=win.ResizeObserver?new win.ResizeObserver(resize):null;
  if(resizeObserver)resizeObserver.observe(canvas);else win.addEventListener('resize',resize);
  const intersection=win.IntersectionObserver?new win.IntersectionObserver(entries=>{
    visible=entries[entries.length-1].isIntersecting;
    if(visible){last=0;wake()}
  },{rootMargin:'56px'}):null;
  if(intersection)intersection.observe(canvas);
  canvas.style.touchAction='pan-y pinch-zoom';
  canvas.style.cursor='grab';
  canvas.addEventListener('pointerdown',e=>{
    if(drag||!e.isPrimary||e.button!==0)return;
    drag={id:e.pointerId,x:e.clientX,y:e.clientY,aim:yaw,tilt:pitch,locked:e.pointerType!=='touch'};
    if(drag.locked)canvas.setPointerCapture(e.pointerId);
    canvas.style.cursor='grabbing';
  });
  canvas.addEventListener('pointermove',e=>{
    if(!drag||e.pointerId!==drag.id)return;
    const dx=e.clientX-drag.x,dy=e.clientY-drag.y;
    if(!drag.locked){
      if(Math.hypot(dx,dy)<7||Math.abs(dy)>Math.abs(dx))return;
      drag.locked=true;
      canvas.setPointerCapture(e.pointerId);
    }
    aim=drag.aim-dx*5.21/Math.max(264,canvas.clientWidth);
    tilt=clamp(drag.tilt+dy*2.36/Math.max(240,canvas.clientHeight),-.305,.70);
    wake();
  });
  function release(e){
    if(!drag||drag.id!==e.pointerId)return;
    if(canvas.hasPointerCapture(e.pointerId))canvas.releasePointerCapture(e.pointerId);
    drag=null;canvas.style.cursor='grab';
  }
  for(const type of ['pointerup','pointercancel','lostpointercapture'])canvas.addEventListener(type,release);
  canvas.addEventListener('webglcontextlost',e=>{e.preventDefault();lost=true;canvas.dataset.renderer='webgl-lost'});
  canvas.addEventListener('webglcontextrestored',()=>{
    try{render=compile(gl);lost=false;restored=true;canvas.dataset.renderer='webgl';last=0;resize()}catch(_){lost=true;canvas.dataset.renderer='webgl-init-error'}
  });
  resize();
  return {
    setMode(next){
      if(next===mode||!['scan','explode','measure'].includes(next))return;
      transition=paused||reduced?null:{from:opened,field:dim,time:0};
      if(next==='scan')phase=transition?-2.36:.918;
      mode=next;wake();
    },
    reset(){
      yaw-=Math.round(yaw/TAU)*TAU;
      aim=0;tilt=0;wake();
    },
    setReduced(value){
      reduced=!!value;if(reduced)phase=.918;last=0;wake();
    },
    setPaused(value){
      const next=!!value;
      if(next!==paused){paused=next;last=0;wake()}
    }
  };
}
