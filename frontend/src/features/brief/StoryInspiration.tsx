import {useState} from 'react';
const stories=[
 {category:'奇幻',title:'倒走的怀表',text:'一家即将关门的钟表店，收到一只会倒着走的怀表。每拨动一次指针，店主就能听到一段遗忘的声音。',lens:'道具特写 → 声音唤醒记忆 → 店主的反应'},
 {category:'亲情',title:'没有寄出的照片',text:'女儿帮父亲整理旧手机，发现他每天都拍一张同一张餐桌的照片，空着的位置一直摆着她喜欢的碗。',lens:'重复的构图，让一个细节改变情绪'},
 {category:'悬疑',title:'电梯里的第十三层',text:'夜班保安收到一段电梯监控，画面中的自己正走进不存在的十三层。此时，身后的电梯响了。',lens:'先建立正常空间，再让声音打破它'},
 {category:'日常',title:'雨停之前',text:'两个陌生人在便利店门口躲雨，都想把最后一把伞让给对方。雨停时，他们终于找到继续聊天的理由。',lens:'固定机位，靠停顿和小动作推进关系'},
 {category:'科幻',title:'最后一次日落',text:'空间站维修员只剩一次向地球发送影像的机会。他放弃记录壮丽星云，把镜头对准一盆刚发芽的番茄。',lens:'大空间与小生命的尺度对照'},
 {category:'喜剧',title:'一张空白菜单',text:'一家小馆的打印机坏了，每张菜单都是空白。老板让客人描述今天的心情，再端出一道意想不到的菜。',lens:'期待、错位、反应，围绕一个笑点'},
 {category:'亲情',title:'门口的灯',text:'搬家的青年最后一次回到旧屋，发现楼道的灯依然被邻居换成了暖色。门上贴着一张没有署名的告别纸条。',lens:'空镜交代离开，细节承接告别'},
 {category:'日常',title:'城市的凌晨五点',text:'清晨的街道还没醒，面包师、清洁工和第一班公交司机依次经过同一个路口，用三个小动作把城市唤醒。',lens:'用同一空间串联三个平行动作'},
];
const categories=['全部',...new Set(stories.map(x=>x.category))];
const resources=[
 {name:'StudioBinder',kind:'编剧与分镜',text:'短片创意与故事展开方法',url:'https://www.studiobinder.com/blog/short-film-ideas-you-can-actually-produce/'},
 {name:'BFI NETWORK',kind:'短片观摩',text:'寻找短片作品与创作者故事',url:'https://www.bfi.org.uk/get-funding-support/bfi-network'},
 {name:'Project Gutenberg',kind:'故事阅读',text:'短篇故事目录，改编前核对当地版权',url:'https://www.gutenberg.org/ebooks/bookshelf/634'},
];
export function StoryInspiration({busy,hasDraft,onUse,duration}:{busy:boolean;hasDraft:boolean;onUse:(text:string)=>void;duration:number}){
 const [category,setCategory]=useState('全部');
 const [selected,setSelected]=useState(stories[0]);
 return <aside className="inspiration-library" aria-label="故事灵感与参考"><section className="inspiration-feature"><div className="studio-kicker"><span/> IDEA NOTEBOOK</div><div className="section-heading"><h2>灵感起点</h2><span className="muted">8 个原创故事种子</span></div><p className="muted">先找到一个想讲的瞬间，再决定怎么拍。</p><div className="inspiration-filters" aria-label="灵感分类">{categories.map(x=><button key={x} type="button" aria-pressed={category===x} onClick={()=>{setCategory(x);if(x!=='全部'&&selected.category!==x)setSelected(stories.find(story=>story.category===x)!);}}>{x}</button>)}</div><div className="inspiration-cards">{stories.filter(x=>category==='全部'||x.category===category).map(x=><button type="button" key={x.title} aria-pressed={selected.title===x.title} onClick={()=>setSelected(x)}><small>{x.category}</small><strong>{x.title}</strong><span>{x.text}</span></button>)}</div><div className="inspiration-detail"><span>{selected.category} · {selected.title}</span><p>{selected.text}</p><small>镜头切入：{selected.lens}</small><button type="button" disabled={busy||hasDraft} onClick={()=>{if(!hasDraft)onUse(selected.text)}}>将这个故事填入简介</button><p className="inspiration-hint" role="status">{hasDraft?'当前简介已有内容；清空后可填入，浏览不会改动草稿。':'仅填入简介，时长和其他设定由你决定。'}</p></div></section><section className="story-rhythm"><div className="section-heading"><h2>让故事落在时间里</h2><span>{duration} 秒</span></div><div className="rhythm-bar" aria-hidden="true"><span/><span/><span/></div><div className="rhythm-labels"><span>建立情境</span><span>发生变化</span><span>留下余韵</span></div><p>{duration<=15?'聚焦一个动作或一个情绪变化，避免塞入完整人生。':duration<=45?'围绕一个目标和一次转折，给人物的反应留一点时间。':'可以展开动机、阻碍与选择，先明确主线，再增加分镜。'}</p><small>写作参考，不会自动规定分镜或修改剧本。</small></section><section className="inspiration-resources"><h2>去别处找一点火花</h2>{resources.map(x=><a href={x.url} key={x.name} target="_blank" rel="noopener noreferrer"><span><small>{x.kind}</small><strong>{x.name} ↗</strong><span>{x.text}</span></span></a>)}<p>外部网站 · 点击后新窗口打开；不会自动抓取或导入内容。</p></section></aside>
}
