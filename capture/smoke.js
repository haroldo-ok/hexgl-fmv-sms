const createGL = require('gl');
const W=64,H=48;
let gl;
try { gl = createGL(W,H,{preserveDrawingBuffer:true}); }
catch(e){ console.log('GL_CREATE_THREW', e.message); process.exit(2); }
if(!gl){ console.log('GL_NULL'); process.exit(3); }
gl.clearColor(0.1,0.4,0.8,1); gl.clear(gl.COLOR_BUFFER_BIT);
const px=new Uint8Array(W*H*4); gl.readPixels(0,0,W,H,gl.RGBA,gl.UNSIGNED_BYTE,px);
console.log('OK pixel0=',px[0],px[1],px[2],px[3],'ext=',!!gl.getExtension('OES_texture_float'));
