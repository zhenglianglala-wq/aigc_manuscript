"""Pure parsing/rendering for memory extraction, evolution, and supersession chains."""
import pytest
from backend.store import DomainError
from workflows.runner import parse_extract_output,parse_evolve_output
from context.assembly import render_memory_block

SCAN=[{'id':'m1','role':'user','content':'a'},{'id':'m2','role':'assistant','content':'b'}]

def test_parse_extract_valid_output_maps_provenance():
    out=parse_extract_output({'candidates':[{'memory_type':'negative','content':'不用闪回','keywords':['闪回'],'source_indexes':[0]}]},SCAN)
    assert out==[{'memory_type':'negative','content':'不用闪回','keywords':['闪回'],'source_message_ids':['m1']}]

def test_parse_extract_rejects_invalid_items():
    with pytest.raises(DomainError) as err:
        parse_extract_output({'candidates':[{'memory_type':'other','content':'x','keywords':[],'source_indexes':[0]}]},SCAN)
    assert err.value.code=='MODEL_OUTPUT_INVALID'
    with pytest.raises(DomainError):
        parse_extract_output({'candidates':[{'memory_type':'core','content':'x','keywords':[],'source_indexes':[9]}]},SCAN)
    with pytest.raises(DomainError):
        parse_extract_output({'candidates':[{'memory_type':'core','content':'x','keywords':['a'*31],'source_indexes':[0]}]},SCAN)
    with pytest.raises(DomainError):
        parse_extract_output({'nope':1},SCAN)

def test_parse_evolve_rejects_unknown_old_id_and_accepts_valid():
    with pytest.raises(DomainError):
        parse_evolve_output({'conflicts':[{'old_id':'ghost','reason':'x'}]},SCAN)
    with pytest.raises(DomainError):
        parse_evolve_output({'conflicts':[{'old_id':'m2','reason':''}]},SCAN)
    out=parse_evolve_output({'conflicts':[{'old_id':'m2','reason':'同一事实的更新'}]},SCAN)
    assert out==[{'old_id':'m2','reason':'同一事实的更新'}]

def test_render_block_includes_previous_on_superseded_chain():
    block=render_memory_block([{'content':'改主投横屏','memory_type':'core','previous':'主投竖屏'}])
    assert '此前：主投竖屏' in block and '已按你的确认调整' in block
    plain=render_memory_block([{'content':'普通记忆','memory_type':'preference'}])
    assert '此前' not in plain
