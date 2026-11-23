package cn.field.penbridge;
final class CanvasTransform {
    float left,top,right,bottom;boolean ready;
    boolean automatic(int canvasWidth,int canvasHeight,int imageWidth,int imageHeight,boolean stretch){if(canvasWidth<=0||canvasHeight<=0||imageWidth<=0||imageHeight<=0){ready=false;return false;}if(stretch)return set(0,0,canvasWidth,canvasHeight);float scale=Math.min((float)canvasWidth/imageWidth,(float)canvasHeight/imageHeight);float w=imageWidth*scale,h=imageHeight*scale;return set((canvasWidth-w)/2,(canvasHeight-h)/2,(canvasWidth+w)/2,(canvasHeight+h)/2);}
    boolean set(float l,float t,float r,float b){ready=Float.isFinite(l)&&Float.isFinite(t)&&Float.isFinite(r)&&Float.isFinite(b)&&r-l>=80&&b-t>=80;if(ready){left=l;top=t;right=r;bottom=b;}return ready;}
    boolean contains(float x,float y){return ready&&x>=left&&x<=right&&y>=top&&y<=bottom;}
    double x(float x){return Math.max(0,Math.min(1,(x-left)/(right-left)));}
    double y(float y){return Math.max(0,Math.min(1,(y-top)/(bottom-top)));}
}
