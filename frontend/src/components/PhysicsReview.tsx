export type PhysicsReport={version:string;verification_status:string;scope:string;temporal_policy:string;questions:{id:string;label:string;trigger:string;question:string}[]};

export function PhysicsReview({report}:{report?:PhysicsReport}){
 if(!report)return null;
 return <details className="physics-review"><summary>物理一致性核查 · 待看图验证</summary><p className="photo-small-info">以下是基于文字识别的核查问题，不代表物理模拟或生成结果已通过验证。</p><p>{report.temporal_policy}</p>{report.questions.length?<ul>{report.questions.map(q=><li key={q.id}><strong>{q.label}</strong><p>{q.question}</p><small>文字线索：{q.trigger}</small></li>)}</ul>:<p>尚未识别到具体机制。生成后仍需检查空间、接触和运动关系。</p>}<p className="photo-small-info">无法从画面确认的项目应记为“无法判断”，不要强行打分。</p></details>;
}
