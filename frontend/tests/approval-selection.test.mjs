import test from 'node:test';
import assert from 'node:assert/strict';
import {readFile} from 'node:fs/promises';
import ts from 'typescript';
const source=await readFile(new URL('../src/domain/approvals.ts',import.meta.url),'utf8');
const js=ts.transpileModule(source,{compilerOptions:{module:ts.ModuleKind.ESNext}}).outputText;
const {usableApprovals}=await import(`data:text/javascript;base64,${Buffer.from(js).toString('base64')}`);
const model={base_url:'https://example.invalid/v1',model:'test',input_price_per_million:1,output_price_per_million:2,max_output_tokens:1000};
const grant={id:'grant',project_id:'p',status:'active',calls_used:0,max_calls:5,budget:null,spent:0,expires_at:'2099-01-01T00:00:00Z',accept_unknown_cost:false,model_binding:{...model}};
test('selection excludes inaccessible, expired, exhausted and mismatched grants',()=>{
 const invalid=[{project_id:'other'},{status:'revoked'},{calls_used:5},{expires_at:'2000-01-01T00:00:00Z'},{model_binding:{...model,model:'other'}},{budget:1,spent:1},{budget:1,spent:.5,reserved:.5}];
 assert.deepEqual(usableApprovals([grant,...invalid.map((patch,i)=>({...grant,id:String(i),...patch}))],'p',model).map(x=>x.id),['grant']);
});
test('unknown prices require explicit acceptance, never inherit a priced grant',()=>{
 const unknown={...model,input_price_per_million:null};
 const base={...grant,model_binding:undefined};
 assert.equal(usableApprovals([base],'p',unknown).length,0);
 assert.equal(usableApprovals([{...base,accept_unknown_cost:true}],'p',unknown).length,1);
});
