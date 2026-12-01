import test from 'node:test';
import assert from 'node:assert/strict';
import {readFile} from 'node:fs/promises';
import vm from 'node:vm';
import ts from 'typescript';

const sourceText=await readFile(new URL('../src/app/App.tsx',import.meta.url),'utf8');
const source=ts.createSourceFile('App.tsx',sourceText,ts.ScriptTarget.Latest,true,ts.ScriptKind.TSX);
const declaration=source.statements.find(s=>ts.isFunctionDeclaration(s)&&s.name?.text==='completeDraftSave');
assert.ok(declaration);
const js=ts.transpileModule(declaration.getText(source),{compilerOptions:{target:ts.ScriptTarget.ES2022}}).outputText;
function complete(cached,submitted,revision){
 const items=new Map(cached===null?[]:[['draft',JSON.stringify(cached)]]);
 const localStorage={getItem:key=>items.get(key)??null,setItem:(key,value)=>items.set(key,value),removeItem:key=>items.delete(key)};
 const result=vm.runInNewContext(`${js}\ncompleteDraftSave`,{localStorage})('draft',submitted,revision);
 return {result:JSON.parse(JSON.stringify(result)),cached:items.has('draft')?JSON.parse(items.get('draft')):null};
}
test('a completed save clears only its submitted snapshot and advances the editor baseline',()=>{
 const submitted={content:'A',base:3};
 assert.deepEqual(complete(submitted,submitted,4),{result:{draft:{content:'A',base:4},hasLaterEdits:false},cached:null});
});
test('typing while a save is pending survives with the committed baseline',()=>{
 const submitted={content:'A',base:3},latest={content:'B',base:3};
 assert.deepEqual(complete(latest,submitted,4),{result:{draft:{content:'B',base:4},hasLaterEdits:true},cached:{content:'B',base:4}});
});
test('a late save does not rebase a draft another editor already based on a newer revision',()=>{
 const submitted={content:'A',base:3},latest={content:'C',base:5};
 assert.deepEqual(complete(latest,submitted,4),{result:{draft:latest,hasLaterEdits:true},cached:latest});
});
