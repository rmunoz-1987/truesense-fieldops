"""Shared signature pad used on client quotes, change orders, and other sign boxes.

Mouse, touch, and pen all go through pointer events. The browser is stopped
from treating the canvas as a draggable image, which had blocked mouse drawing.
"""

SIG_PAD_JS = r'''
function foBindSigPad(canvas, opts){
  opts=opts||{};
  var ctx=canvas.getContext("2d");
  var drawing=false, inked=false, pad={};
  var submit=opts.submit||null;
  if(typeof submit==="string")submit=document.querySelector(submit);
  function setInked(v){
    inked=!!v;
    canvas.dataset.ink=inked?"1":"";
    if(submit)submit.disabled=!inked;
    if(typeof opts.onChange==="function")opts.onChange(inked);
  }
  function contentRect(){
    var r=canvas.getBoundingClientRect();
    var cs=getComputedStyle(canvas);
    var bl=parseFloat(cs.borderLeftWidth)||0,bt=parseFloat(cs.borderTopWidth)||0;
    var br=parseFloat(cs.borderRightWidth)||0,bb=parseFloat(cs.borderBottomWidth)||0;
    var pl=parseFloat(cs.paddingLeft)||0,pt=parseFloat(cs.paddingTop)||0;
    var pr=parseFloat(cs.paddingRight)||0,pb=parseFloat(cs.paddingBottom)||0;
    return {left:r.left+bl+pl,top:r.top+bt+pt,width:Math.max(1,r.width-bl-br-pl-pr),height:Math.max(1,r.height-bt-bb-pt-pb)};
  }
  function size(){
    var r=contentRect();
    var dpr=window.devicePixelRatio||1;
    var cssW=Math.max(1,r.width), cssH=Math.max(1,r.height||160);
    canvas.width=Math.round(cssW*dpr);
    canvas.height=Math.round(cssH*dpr);
    ctx.setTransform(dpr,0,0,dpr,0,0);
    ctx.lineWidth=opts.lineWidth||2.6;
    ctx.lineCap="round";
    ctx.lineJoin="round";
    ctx.strokeStyle="#111";
  }
  function pt(e){
    var r=contentRect();
    return [e.clientX-r.left,e.clientY-r.top];
  }
  canvas.style.touchAction="none";
  canvas.style.userSelect="none";
  canvas.style.webkitUserSelect="none";
  canvas.style.msUserSelect="none";
  canvas.style.webkitUserDrag="none";
  canvas.setAttribute("draggable","false");
  canvas.addEventListener("dragstart",function(e){e.preventDefault()});
  canvas.addEventListener("pointerdown",function(e){
    if(e.pointerType==="mouse"&&e.button!==0)return;
    e.preventDefault();
    drawing=true;
    try{canvas.setPointerCapture(e.pointerId)}catch(err){}
    var p=pt(e);
    ctx.beginPath();
    ctx.moveTo(p[0],p[1]);
    ctx.lineTo(p[0]+0.1,p[1]+0.1);
    ctx.stroke();
    setInked(true);
  });
  canvas.addEventListener("pointermove",function(e){
    if(!drawing)return;
    e.preventDefault();
    var p=pt(e);
    ctx.lineTo(p[0],p[1]);
    ctx.stroke();
  });
  function end(e){
    if(e)e.preventDefault();
    drawing=false;
    if(e){try{canvas.releasePointerCapture(e.pointerId)}catch(err){}}
  }
  canvas.addEventListener("pointerup",end);
  canvas.addEventListener("pointercancel",end);
  window.addEventListener("resize",function(){if(!inked)size()});
  size();
  setInked(false);
  pad.clear=function(){
    ctx.setTransform(1,0,0,1,0,0);
    ctx.clearRect(0,0,canvas.width,canvas.height);
    size();
    setInked(false);
  };
  pad.hasInk=function(){return inked};
  pad.dataURL=function(){
    var o=document.createElement("canvas");
    o.width=canvas.width;o.height=canvas.height;
    var ox=o.getContext("2d");
    ox.fillStyle="#fff";
    ox.fillRect(0,0,o.width,o.height);
    ox.drawImage(canvas,0,0);
    return o.toDataURL("image/png");
  };
  canvas._foPad=pad;
  return pad;
}
'''.strip()

SIG_PAD_PLACEHOLDER = '__SIG_PAD_JS__'


def inject_sig_js(html):
    if not html or SIG_PAD_PLACEHOLDER not in html:
        return html
    return html.replace(SIG_PAD_PLACEHOLDER, SIG_PAD_JS)
