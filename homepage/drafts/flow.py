# Vertical flowchart -> inline SVG. rows: list of lists of (id, label, kind, col); col in L,C,R. edges: (from,to[,label])
import html
W=600; BH_LINE=20; PAD=14; GAP=44
X={"C":(110,380),"L":(20,265),"R":(315,265)}
def svg(rows, edges, title):
    boxes={}; y=10; parts=[]
    for row in rows:
        h=max(len(b[1].split("\n")) for b in row)*BH_LINE+2*PAD
        for bid,label,kind,col in row:
            x,w=X[col]; boxes[bid]=(x,y,w,h)
            parts.append(f'<rect class="fl-box fl-{kind}" x="{x}" y="{y}" width="{w}" height="{h}" rx="9"/>')
            lines=label.split("\n"); ty=y+h/2-(len(lines)-1)*BH_LINE/2+5
            for i,l in enumerate(lines):
                cls="fl-t" if i==0 else "fl-s"
                parts.append(f'<text class="{cls}" x="{x+w/2}" y="{ty+i*BH_LINE}" text-anchor="middle">{html.escape(l)}</text>')
        y+=h+GAP
    arrows=[]
    for e in edges:
        a,b=boxes[e[0]],boxes[e[1]]
        x1,y1=a[0]+a[2]/2,a[1]+a[3]; x2,y2=b[0]+b[2]/2,b[1]-3
        if abs(x1-x2)>1 and a[2]<300 and b[2]>300: x2=x1  # side box into wide box: drop straight
        if abs(x1-x2)>1 and a[2]>300 and b[2]<300: x1=x2
        arrows.append(f'<line class="fl-a" x1="{x1}" y1="{y1}" x2="{x2}" y2="{y2}" marker-end="url(#fl-ar)"/>')
        if len(e)>2: arrows.append(f'<text class="fl-l" x="{(x1+x2)/2+8}" y="{(y1+y2)/2+4}">{html.escape(e[2])}</text>')
    H=y-GAP+10
    return (f'<figure class="flow"><svg viewBox="0 0 {W} {H}" role="img" aria-label="{html.escape(title)}">'
            '<defs><marker id="fl-ar" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto"><path d="M0,0L10,5L0,10z" class="fl-ah"/></marker></defs>'
            + "".join(arrows+parts) + f'</svg><figcaption>{html.escape(title)}</figcaption></figure>\n\n')
