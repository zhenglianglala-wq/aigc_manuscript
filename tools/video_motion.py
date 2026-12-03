"""Continuity requirements shared by compiled and model-polished video prompts."""

MOTION_RULES_ZH = (
    '逐秒时间点只标记动作进度。镜头需要推进时，沿一条稳定轨迹轻缓起步，平滑过渡到目标景别，接近终点时自然减速。',
    '跨秒保持运动方向、位置和速度连续，前后景视差随镜头位置自然变化。主体动作与运镜分别连贯，保留原设定的定镜、停顿、碰撞和明确切镜。',
    '保持原定时长，优先原生 24 fps 或更高，使用足量彼此不同的中间帧，避免重复帧、画面停住后跳位和分段重启。GIF 使用工具可生成的最多帧数。',
)
MOTION_RULES_EN = (
    'Use second marks as progress cues. Within each continuous take, ease into any camera move, follow one stable trajectory, and ease out at the intended framing.',
    'Carry direction, position and speed across beat boundaries with natural parallax. Keep camera and subject motion coherent independently. Preserve scripted holds, static shots, impacts and explicit cuts.',
    'Keep the planned duration. Prefer native 24 fps or higher with distinct intermediate frames. Avoid repeated frames, freeze-and-jump motion and restarts. For GIF, use the highest frame count the tool supports.',
)
POLISH_MOTION_ZH = ('优先原生 24 fps 或更高。', '镜头与主体跨帧连续，使用足量不同的中间帧。')
POLISH_MOTION_EN = ('Prefer native 24 fps or higher.', 'Keep camera and subject motion continuous across distinct intermediate frames.')


def motion_suffix(brief, *, compact=False):
    """Keep boilerplate out of any user-specified literal exclusions."""
    chinese = (brief.get('language') or 'zh').lower().startswith('zh')
    if compact:
        rules = POLISH_MOTION_ZH if chinese else POLISH_MOTION_EN
    else:
        rules = MOTION_RULES_ZH if chinese else MOTION_RULES_EN
    allowed = [rule for rule in rules if not any(term in rule for term in brief.get('must_avoid', []))]
    return '\n\n' + ' '.join(allowed) if allowed else ''
