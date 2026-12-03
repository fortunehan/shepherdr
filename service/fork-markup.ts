// Fork (ADR 0001): many numbered marks on an artifact page. artifact-links.ts puts MARKS_JS before its link catcher,
// so this runs first in every artifact page; no imports.
//
// While the app has Mark up on ({shepherdr:"markup",on:true}, the same word the link catcher hears) this script owns
// the page's taps (its capture listener runs before the catcher's and stops it, so no single pin is drawn):
//   - a tap on a picture says {shepherdr:"mark",kind:"picture",...} with its file name, alt text, natural size and
//     where in it;
//   - any other tap says {shepherdr:"mark",kind:"point",...}, a moment later, so a double click that picks a word
//     is no tap;
//   - selected words (mouse or a phone's long press), once they settle, say {shepherdr:"sel",kind:"quote",...} with
//     the words and a little of what comes before and after; {shepherdr:"sel"} alone when nothing is selected.
// Each carries where it is: x, y as fractions of the whole page, px, py and the page's W, H in px, the tag and the
// start of its text, and an anchor (path: a CSS path to the element, rx, ry: the spot as fractions of it).
// It asks for the numbered pins with {shepherdr:"marks?"} and draws what the app sends ({shepherdr:"marks",list,clear})
// in the page itself, each on its element where that is now, so pins stay on the content as it scrolls or reflows.
export const MARKS_JS = `(function(){if(window.parent===window)return;
var S=function(m){try{parent.postMessage(m,"*")}catch(x){}};
var on=false,list=[],pins=[],selT=0,tapT=0,had=false;
var de=function(){return document.documentElement};
var clip=function(s,n){s=String(s||"").replace(/\\s+/g," ").trim();return s.length>n?s.slice(0,n-1)+"\\u2026":s};
var pathOf=function(el){var p=[];while(el&&el.nodeType===1&&el!==de()&&p.length<16){
if(el.id&&/^[A-Za-z][\\w-]*$/.test(el.id)){p.unshift("#"+el.id);break}
var i=1,s=el;while((s=s.previousElementSibling))i++;p.unshift(el.tagName.toLowerCase()+":nth-child("+i+")");el=el.parentElement}return p.join(">")};
var where=function(el,px,py){var r=el.getBoundingClientRect(),W=Math.max(1,de().scrollWidth),H=Math.max(1,de().scrollHeight);
var cx=px-scrollX,cy=py-scrollY;
return{x:px/W,y:py/H,px:Math.round(px),py:Math.round(py),W:W,H:H,path:pathOf(el),
rx:r.width?(cx-r.left)/r.width:0,ry:r.height?(cy-r.top)/r.height:0,tag:el.tagName.toLowerCase(),text:clip(el.innerText||el.textContent,80)}};
var spot=function(m){var el=null;if(m.path){try{el=document.querySelector(m.path)}catch(x){}}
if(el){var r=el.getBoundingClientRect();if(r.width||r.height)return{l:r.left+scrollX+m.rx*r.width,t:r.top+scrollY+m.ry*r.height}}
return{l:m.x*de().scrollWidth,t:m.y*de().scrollHeight}};
var draw=function(){for(var i=0;i<pins.length;i++)pins[i].remove();pins=[];if(!on)return;
for(var j=0;j<list.length;j++){var m=list[j],p=spot(m),d=document.createElement("div");d.setAttribute("aria-hidden","true");
d.setAttribute("data-shepherdr-pin",String(m.n));d.textContent=String(m.n);
d.style.cssText="position:absolute;z-index:2147483647;box-sizing:border-box;min-width:22px;height:22px;padding:0 6px;margin:-11px 0 0 -11px;border-radius:11px;"
+"background:#0a0a0a;color:#fff;box-shadow:0 0 0 2px #fff,0 1px 4px rgba(0,0,0,.4);font:600 12px/22px system-ui,sans-serif;text-align:center;pointer-events:none";
d.style.left=Math.round(p.l)+"px";d.style.top=Math.round(p.t)+"px";de().appendChild(d);pins.push(d)}};
var name=function(u){u=String(u||"");var q=u.split(/[?#]/)[0].split("/").pop()||"";try{q=decodeURIComponent(q)}catch(x){}return clip(q||u,120)};
addEventListener("message",function(e){var d=e.data;if(e.source!==parent||!d)return;
if(d.shepherdr==="markup"){on=!!d.on;if(on)S({shepherdr:"marks?"});else list=[];draw()}
else if(d.shepherdr==="marks"){list=Array.isArray(d.list)?d.list.slice(0,200):[];if(d.clear){try{getSelection().removeAllRanges()}catch(x){}}draw()}});
addEventListener("resize",function(){if(on)draw()});
addEventListener("load",function(){if(on)draw()});
var picked=function(){var s=window.getSelection&&getSelection();return!!(s&&!s.isCollapsed&&String(s).trim())};
addEventListener("click",function(e){if(!on)return;e.preventDefault();e.stopImmediatePropagation();
clearTimeout(tapT);if(e.detail>1||picked())return;
var t=e.target;if(!t||t.nodeType!==1)t=de();var w=where(t,e.pageX,e.pageY);
if(t.tagName==="IMG"){var r=t.getBoundingClientRect();
w.kind="picture";w.src=name(t.currentSrc||t.src);w.alt=clip(t.alt,120);w.iw=t.naturalWidth||0;w.ih=t.naturalHeight||0;
w.fx=r.width?(e.clientX-r.left)/r.width:0;w.fy=r.height?(e.clientY-r.top)/r.height:0}
else w.kind="point";w.shepherdr="mark";tapT=setTimeout(function(){if(!picked())S(w)},280)},true);
document.addEventListener("selectionchange",function(){if(!on)return;clearTimeout(selT);selT=setTimeout(function(){
var sel=getSelection(),q=sel?clip(String(sel),1000):"";
if(!q||sel.isCollapsed||!sel.rangeCount){if(had)S({shepherdr:"sel"});had=false;return}
var g=sel.getRangeAt(0),a=g.startContainer,b=g.endContainer,el=a.nodeType===1?a:a.parentElement;if(!el)return;
var rs=g.getClientRects(),r=rs&&rs.length?rs[0]:g.getBoundingClientRect();
var before=a.nodeType===3?a.textContent.slice(Math.max(0,g.startOffset-60),g.startOffset):"";
var after=b.nodeType===3?b.textContent.slice(g.endOffset,g.endOffset+60):"";
var w=where(el,r.left+scrollX,r.top+(r.height||0)/2+scrollY);w.shepherdr="sel";w.kind="quote";w.quote=q;w.before=clip(before,60);w.after=clip(after,60);
had=true;S(w)},350)})})();`;
