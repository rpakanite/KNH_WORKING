const fs=require('fs');
const {Document,Packer,Paragraph,TextRun,Table,TableRow,TableCell,WidthType,ShadingType,BorderStyle,AlignmentType,VerticalAlign,TextDirection,HeightRule,TableLayoutType}=require('docx');
const LH=530;
const F='맑은 고딕', CORAL='CF5745', GRAY='54534E', BG='F2F0E1', LINE='B9B7A8';
const W=10006; // content width (A4 11906 - 1000 - 900)
const r=(t,o={})=>new TextRun({text:t,font:F,size:20,...o});
const nb={style:BorderStyle.NONE,size:0,color:'FFFFFF'};
const NB={top:nb,bottom:nb,left:nb,right:nb};
const p=(c,o={})=>new Paragraph({spacing:{after:40,line:276},...o,children:Array.isArray(c)?c:[r(c)]});
// writing line
const dl={style:BorderStyle.DOTTED,size:6,color:LINE};
const lines=(n,first='')=>new Table({width:{size:7766,type:WidthType.DXA},columnWidths:[7766],layout:TableLayoutType.FIXED,rows:Array.from({length:n},(_,i)=>new TableRow({height:{value:LH,rule:HeightRule.EXACT},children:[new TableCell({width:{size:7766,type:WidthType.DXA},verticalAlign:VerticalAlign.BOTTOM,borders:{top:nb,left:nb,right:nb,bottom:dl},margins:{left:0,right:0,bottom:20},children:[p([r(i==0?first:'',{size:22})],{spacing:{after:0}})]})]}))});

// header: title | coral block | vertical subtitle
const header=new Table({width:{size:W+700,type:WidthType.DXA},columnWidths:[7406,2000,1300],layout:TableLayoutType.FIXED,borders:{top:nb,bottom:nb,left:nb,right:nb,insideHorizontal:nb,insideVertical:nb},
 rows:[new TableRow({height:{value:2000,rule:HeightRule.EXACT},children:[
  new TableCell({width:{size:7406,type:WidthType.DXA},borders:NB,verticalAlign:VerticalAlign.BOTTOM,children:[
    p([r('중학교 1학년 · 생각을 키우는 시간',{size:18,color:GRAY})],{spacing:{after:60}}),
    p([r('나는 누구일까요? ',{size:40,bold:true}),r('나를 찾는 보고서',{size:40,bold:true,color:CORAL})],{spacing:{after:120}})]}),
  new TableCell({width:{size:2000,type:WidthType.DXA},borders:NB,shading:{type:ShadingType.CLEAR,fill:CORAL,color:'auto'},verticalAlign:VerticalAlign.BOTTOM,margins:{left:200,bottom:200},children:[
    p([r('산나비',{size:28,bold:true,color:'FFFFFF'})],{spacing:{after:0}}),
    p([r('생각 학습지',{size:22,bold:true,color:'8E2F22'})],{spacing:{after:0}})]}),
  new TableCell({width:{size:1300,type:WidthType.DXA},borders:NB,textDirection:TextDirection.BOTTOM_TO_TOP_LEFT_TO_RIGHT,verticalAlign:VerticalAlign.CENTER,children:[
    p([r('who am I?',{size:22,bold:true})],{alignment:AlignmentType.CENTER,spacing:{after:0}})]}),
 ]})]});

// info table: label | value | label | value, bottom lines only
const iw=[1800,3203,1500,3503];
const ib={top:nb,left:nb,right:nb,bottom:{style:BorderStyle.SINGLE,size:6,color:'000000'}};
const icell=(t,w,bold)=>new TableCell({width:{size:w,type:WidthType.DXA},borders:ib,verticalAlign:VerticalAlign.BOTTOM,margins:{left:80,top:60,bottom:60},children:[p([r(t,bold?{bold:true}:{color:'444444'})],{spacing:{after:0}})]});
const info=new Table({width:{size:W,type:WidthType.DXA},columnWidths:iw,layout:TableLayoutType.FIXED,rows:[
 ['학년·반·번호','1학년    반    번','이름',''],
 ['날짜','      월      일','본 영상','산나비 전체 스토리'],
].map(row=>new TableRow({height:{value:520,rule:HeightRule.ATLEAST},children:row.map((t,i)=>icell(t,iw[i],i%2==0))}))});

const bar=()=>new Paragraph({spacing:{before:120,after:60},border:{bottom:{style:BorderStyle.SINGLE,size:24,color:CORAL,space:1}},children:[]});

// body rows
const lw=[2000,8006];
const sep={style:BorderStyle.SINGLE,size:6,color:GRAY};
const row=(label,kids,last)=>new TableRow({cantSplit:true,children:[
 new TableCell({width:{size:lw[0],type:WidthType.DXA},borders:{top:nb,left:nb,right:nb,bottom:last?nb:sep},margins:{top:140,bottom:160,left:60},children:label.map(l=>p([r(l,{size:22,bold:true,color:CORAL})],{spacing:{after:0}}))}),
 new TableCell({width:{size:lw[1],type:WidthType.DXA},borders:{top:nb,left:nb,right:nb,bottom:last?nb:sep},margins:{top:140,bottom:160,left:120},children:kids}),
]});
const q=(t)=>p([r(t,{bold:true})],{spacing:{before:60,after:40}});
const body=new Table({width:{size:W,type:WidthType.DXA},columnWidths:lw,layout:TableLayoutType.FIXED,rows:[
 row(['1. 생각 열기'],[
  p('"인격"은 나를 나답게 만드는 것이에요. 내 생각, 마음, 기억, 그리고 내가 무엇을 고르는지가 모두 들어 있어요.'),
  q('영상을 보기 전에, 나를 나답게 만드는 것을 세 가지 써 보세요.'),
  lines(1,'①                              ②                              ③'),
 ]),
 row(['2. 이야기 속으로'],[
  p('주인공은 몸을 잃고 "인격 데이터"로만 남았어요. 그런데도 끝까지 딸 마리를 찾아가요.'),
  q('그래도 주인공은 마리의 아빠일까요?    ( 그렇다  /  아니다 )'),
  p([r('그렇게 생각한 까닭',{size:18,color:GRAY})],{spacing:{after:0}}),lines(2),
 ]),
 row(['3. 기억과 나'],[
  p('마고 그룹은 주인공에게 "딸이 죽었다"는 가짜 기억을 넣었어요. 그래서 주인공은 복수에 나섰어요. 기억을 되찾은 뒤에는 하모니카로 "산나비"를 연주해 마리를 구해요.'),
  q('가짜 기억 때문에 한 행동도 주인공 "자신"의 행동일까요? 내 생각과 까닭을 써 보세요.'),
  lines(2),
 ]),
 row(['4. 나를 나로','    만드는 것'],[
  q('아래 네 가지 중 "나"를 만드는 데 중요한 순서대로 1~4를 써 보세요.'),
  p([r('기억 (     )        선택 (     )        관계 (     )        몸 (     )',{size:22})],{spacing:{before:60,after:80}}),
  p([r('1위로 고른 까닭',{size:18,color:GRAY})],{spacing:{after:0}}),lines(2),
 ]),
 row(['5. 정리하기'],[
  q('다른 사람과 나를 구분하는 것은 무엇일까요? 앞의 답을 바탕으로 써 보세요.'),
  p([r('다른 사람과 나를 구분하는 것은 "                                        "이에요.',{size:22})],{spacing:{before:80,after:80}}),
  p([r('왜냐하면',{size:18,color:GRAY})],{spacing:{after:0}}),lines(3),
 ],true),
]});

const doc=new Document({
 background:{color:BG},
 styles:{default:{document:{run:{font:F,size:20}}}},
 sections:[{properties:{page:{size:{width:11906,height:16838},margin:{top:0,bottom:600,left:1000,right:200,header:0,footer:300}}},
  children:[header,p('',{spacing:{after:200}}),info,bar(),body,bar()]}]});
Packer.toBuffer(doc).then(b=>{fs.writeFileSync('identity_worksheet.docx',b);console.log('ok')});
