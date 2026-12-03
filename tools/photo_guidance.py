"""Scene-specific writing guidance, never an image score or a user preference store."""
import re
from tools.physics_guidance import physics_guidance

VERSION = '1.2'
GENERAL_CHECKS = (
    '显式光线、媒介、景深和构图优先；不能用更写实为由改掉柔光或风格。硬约束冲突时标记待确认，不声称已同时满足。',
    '先保留明确事实、数量、左右关系、准确文字和禁止项；补充建议不能覆盖这些要求。',
    '每个字段只承担一个职责，同一事实不用在多个字段反复展开；未要求的背景、配色、景深不写成硬性限制。',
    '没有用户依据时不新增人物、品牌、文案或情节；环境生活感可来自已有空间的结构、纹理与使用痕迹。',
    '新增选择写入assumptions，并与正向字段保持一致；assumptions不是额外Prompt，也不能包含相反方案。',
)
DIRECTION_CHECK = '商业方向突出产品可读性；忠实方向保留原场景。产品不默认等于广告大片，风格化媒介也不强制摄影纹理。'


def scene_guidance(brief, direction='faithful', instruction=''):
    text = brief['description'] + ' ' + ' '.join(brief.get('must_include', [])) + ' ' + instruction
    media=r'扁平|插画|卡通|动漫|水彩|油画|像素'
    # Routing only: remove common negated medium mentions before looking for
    # an explicit style in the brief or current edit instruction.
    medium_text=re.sub(r'(?:不要|禁止|避免|不用|不是|非|不采用|不使用)\s*(?:任何|使用|采用)?\s*(?:'+media+r')', '', text)
    stylized = bool(re.search(media, brief.get('style', '')+' '+medium_text))
    detail_policy = {
        'priority': ['用户明确事实与禁止项', '必要的空间及物理关系', '已有对象的可见质感', '可选装饰'],
        'default': '优先细化已有实体，不默认添加人物、摆件或背景故事。',
        'selection': '通常只选2至3条最相关的可见线索；这是写作建议，不限制用户硬约束数量，不机械截断文本。',
        'additions': '用户要求丰富环境或生活化时，才选择少量相关陈设并记入assumptions；不得违反数量、留白及禁止项。',
        'framing': '未要求裁切时，保留识别主要动作与支撑关系所需的主体轮廓；特写、局部与裁切要求优先。',
        'separation': '机制选择与检查问题留在指导元数据；最终Prompt只写可见画面，不堆叠定律名称、推理或全部示例。',
    }
    checks = list(GENERAL_CHECKS)
    profiles = []
    if not stylized:
        checks.append('采用写实摄影时，用主光方向、接触阴影、材质反射和空间尺度描述真实感；不要默认低饱和、纯色背景或浅景深。清晰环境与主体突出可以并存，明确要求虚化时仍须遵从。')
    if re.search(r'人像|人物|女子|男子|成年人|女孩|男孩|女人|男人|portrait', text, re.I):
        profiles.append('person')
        checks.append('人物姿态只描述可执行的身体关系；存在托抱时说明手掌承托位置、被抱物与躯干的相对尺度，保留用户明确体型，不放大被抱物来抢占视觉中心。')
    if re.search(r'产品|香水|商品|瓶|金属|玻璃|陶瓷|苹果|笔记本|product', text, re.I):
        profiles.append('material')
        checks.append('按输入里实际存在的材质补少量可见线索：玻璃厚度与液面、金属反射、书页切面、陶瓷接触阴影或果皮色差。不要把这些示例变成新增物品清单。')
    if re.search(r'左|右|中间|正好|互不遮挡|俯拍|exactly', text, re.I):
        profiles.append('layout')
        checks.append('先确保用户数量、位置、无遮挡关系，再写物件体积、共同光源与接触阴影；避免把统一光照写成完全无阴影。')
    if re.search(r'海报|标题|排版|poster|typography', text, re.I):
        profiles.append('typography')
        checks.append('准确文字逐字保留，明确标题层级、可读性和留白。简洁排版不等于纯色或扁平背景；未要求时不排除真实空间，用户明确要求纯色、扁平或无窗景时必须保留。不得添加其他文案。')
    if re.search(r'跃|跳|跑|跨|腾空|运动|jump|running', text, re.I):
        profiles.append('motion')
        checks.append('选择单个动作阶段，协调重心、前后腿、起跳与落点方向，以及已有手持物的握持关系。明确跃步允许短暂双脚离地；不为了看似稳定改成站立或普通跨步。水花和运动模糊应对应动作，不能据此自动判定图像物理正确。')
    if re.search(r'夜|霓虹|雨|night|neon', text, re.I):
        profiles.append('night')
        checks.append('区分现场灯源、主体受光和湿地反射；保留可辨的建筑与路面层次，不把所有背景都化成霓虹光斑。只在用户要求的媒介内增强细节，不把写实默认改成动漫。')
    checks.append(DIRECTION_CHECK)
    return {'version': VERSION, 'direction': direction, 'profiles': profiles, 'checks': checks,
            'detail_policy':detail_policy,
            'physics':physics_guidance(brief,'photo',instruction),
            'scope': '写作指导，非视觉验证；不得推断图像质量或自动保存用户偏好。'}


def photo_model_guidance(guidance):
    """Use applicable writing checks and physical cues without report metadata."""
    checks = [check for check in guidance['checks'] if check not in GENERAL_CHECKS and check != DIRECTION_CHECK]
    cues = [mechanism['write'] for mechanism in guidance['physics']['mechanisms']]
    return {key: values for key, values in (('checks', checks), ('physical_cues', cues)) if values}
