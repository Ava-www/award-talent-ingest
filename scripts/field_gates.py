#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""award-talent-ingest v1.3.0 字段格式与原文证据门禁（纯标准库、无网络依赖）。

覆盖用户与主库统一拍板口径：
1. 入学年份（30/36/42）：只接受官方原文入学证据，严禁毕业年减学制反推，拦截父辈/政府工作等非入学语境；
2. 其他重要奖项（23）：区分 国际大奖 / 国家级 / 校级荣誉 三层标签，带本人主语门禁防把他人奖项串档；
3. 大科学装置（61）：装置规范名（中文与英文）+ 必须写明“本人与装置关系”，空泛同名不写；
4. 机构类型（59）：仅 大学/研究机构/企业/医院 四词；跨类别主职歧义转人工确认；
5. 工作地（63）与机构名称（58）：中文（English），国家中文 格式校验、HTML 实体清洗；
6. 含括号/尖括号 DOI 完整提取（防旧正则截断导致 OpenAlex 404 与误判主节点缺失）；
7. ORCID（71）：错号清空防回写提示、纯 ORCID 格式与 MOD 11-2 校验（官方 personal-details 姓名核对仍由 metrics_core 执行）。

直接运行自检：python3 field_gates.py --self-test
"""
import html
import json
import re
import sys

INSTITUTION_TYPES = ('大学', '研究机构', '企业', '医院')
AWARD_TIERS = ('国际大奖', '国家级', '校级荣誉')
ENROLL_COLS = (30, 36, 42)

# 常用大科学装置规范中英名称词典（非穷尽；未收录的新装置须有国家级/大科学工程官方定义依据）
FACILITY_LEXICON = {
    'LIGO': '激光干涉引力波天文台',
    'Virgo': '室女座引力波探测器',
    'KAGRA': '神冈引力波探测器',
    'IceCube': '冰立方中微子天文台',
    'Super-Kamiokande': '超级神冈探测器',
    'VLT': '甚大望远镜',
    'Keck': '凯克天文台望远镜',
    'JWST': '詹姆斯·韦布空间望远镜',
    'HST': '哈勃空间望远镜',
    'LHC': '大型强子对撞机',
    'LEP': '大型正负电子对撞机',
    'Tevatron': '万亿电子伏特加速器',
    'SLAC': '斯坦福线性加速器',
    'ITER': '国际热核聚变实验堆',
    'NIF': '国家点火装置',
    'FAST': '500米口径球面射电望远镜',
    'SKA': '平方公里阵列射电望远镜',
    'ELT': '欧洲极大望远镜',
    'JCMT': '詹姆斯·克拉克·麦克斯韦望远镜',
    'CSNS': '中国散裂中子源',
    'X-FEL': '自由电子激光装置',
}

CORP_CUE = re.compile(r'\b(Corporation|Corp\.|Inc\.|Ltd\.|Company|LLC|GmbH|3Com|Ltd\b)\b|公司|株式会社', re.I)
UNIV_CUE = re.compile(r'\b(University|College|Institute of Technology)\b|大学|学院', re.I)
HOSP_CUE = re.compile(r'\b(Hospital|Medical Center|Clinic)\b|医院', re.I)
RES_INST_CUE = re.compile(r'\b(Research Institute|Institute for Advanced Study|Max Planck Institute|Laborator\w*)\b|研究院|研究所', re.I)


def extract_dois(text):
    """从文本提取完整 DOI（支持含括号与尖括号的 Crossref 旧式 DOI），清理句末标点与多余右括号并保序去重。"""
    out, seen = [], set()
    for m in re.finditer(r'10\.\d{4,9}/\S+', str(text or ''), flags=re.I):
        s = m.group(0)
        # 只去掉确定不是 DOI 主体的句末标点：英文句点、逗号、中文标点
        s = s.rstrip('.,。，、')
        # 右括号比左括号多时（说明右括号是句子闭合括号），循环去掉多余的右括号
        while s.endswith(')') and s.count(')') > s.count('('):
            s = s[:-1]
        if len(s) > 7 and s not in seen:
            seen.add(s)
            out.append(s)
    return out


def split_doi_list(text):
    """从 v[56]（规范以“; ”分隔）或用户传入的 DOI 列表中切分 DOI。
    关键：部分旧式 Crossref DOI 自身含“;”且无空格（如 10.1175/1520-0469(1967)024<0241:teotaw>2.0.co;2），
    绝不能简单按裸分号 split，否则会把 DOI 内部 ;2 切断成残串并导致 OpenAlex 404。
    规则：遇到分号时，仅当其后紧跟空白、中文分号或下一个 10. 开头的新 DOI 时才视为分隔符；其后是字符且无空格（如 ;2）则保留为 DOI 一部分。"""
    pat = re.compile(r'10\.\d{4,9}/(?:[^\s；;]|;(?!(?:\s|10\.\d{4,9}/)))+', re.I)
    out, seen = [], set()
    for m in pat.finditer(str(text or '')):
        s = m.group(0).rstrip('.,，、')
        while s.endswith(')') and s.count(')') > s.count('('):
            s = s[:-1]
        if len(s) > 7 and s.lower() not in seen:
            seen.add(s.lower())
            out.append(s)
    return out


def clean_html_entities(val):
    return html.unescape(str(val or ''))


def validate_workplace_63(val):
    """工作地格式：中文地名（English地名），国家中文，例如“奥赛（Orsay），法国”。"""
    s = str(val or '').strip()
    if not s:
        return True
    return bool(re.fullmatch(r'[^（）()，,]+（[A-Za-z][A-Za-z0-9 .\'\-]*），[^，,]+', s))


def validate_institution_type_59(val):
    s = str(val or '').strip()
    return s == '' or s in INSTITUTION_TYPES


def institution_type_defer_check(org21_text, org58_text=''):
    """判断机构类型 59 是否因跨类别主职歧义需转人工（不强行默认高校）。
    返回 (defer_bool, reason)。仅同一词表内的并列（如两所大学并列）不触发歧义。"""
    txt = f'{org21_text or ""} {org58_text or ""}'.strip()
    if not txt:
        return True, '获奖时机构与规范机构名称均为空，无法判断机构类型'
    has_corp, has_univ = bool(CORP_CUE.search(txt)), bool(UNIV_CUE.search(txt))
    has_hosp = bool(HOSP_CUE.search(txt))
    # 企业+高校并列（且高校不是单纯出现“大学教授”等说明）或医院/研究所主职难辨
    if has_corp and has_univ:
        return True, '企业与高校机构信息并存，主职归属（企业 vs 大学）需人工确认'
    if has_hosp and (has_univ or bool(RES_INST_CUE.search(txt))):
        # 医学院附属医院写为大学附属医院常见，这里仅在同时出现独立研究所/中心并列时提醒
        if re.search(r'[;；/]', txt):
            return True, '医院与研究机构/高校并列出现分号分隔，主职归属需人工确认'
    return False, ''


def validate_enrollment_year(col, year_str, quote, grad_year='', en_surname=''):
    """入学年份证据门禁（只输出 True/False 与原因；绝不计算或生成入学年份数值）。
    接受：
      a) 本人第一人称（I/my）入学句（enrolled / entered university, college, graduate school, doctoral program / went to university, college）；
      b) 带本人英文姓氏的第三人称官方传记入学句（传 en_surname 且姓氏在入学动词附近）；
      c) 官方 CV Education 明确就读区间行（YYYY–YYYY + 学位缩写/校名，左端为目标入学年）。
    拒绝：
      祖辈/亲属主语句、entered government service（进入政府工作）等非入学句、无第一人称也无本人姓氏佐证的 He/She went to 裸句。
    """
    s_col = int(col)
    if s_col not in ENROLL_COLS:
        return False, '入学年份列仅允许 30/36/42'
    ys = str(year_str or '').strip()
    q = re.sub(r'\s+', ' ', str(quote or '').strip())
    if not re.fullmatch(r'(?:19|20)\d{2}', ys) or ys not in q:
        return False, '年份须为四位数且原样出现在官方引句中'
    if not q:
        return False, '引句为空'

    # 非入学“entered/entered into”陷阱词
    if re.search(r'entered\s+(?:government|politics|public\s+service|military|the\s+army|service\b)', q, flags=re.I):
        return False, 'entered 后接政府/军队/公共事务，属职业起点非入学'

    grad_y = str(grad_year or '').strip()
    if grad_y.isdigit() and int(grad_y) <= int(ys):
        return False, f'入学年份 {ys} 不早于学位授予年份 {grad_y}，逻辑矛盾'

    # c) 官方 Education 就读区间（如 1969–1972 BSc / 1969-1972 ... University）
    range_pat = re.compile(r'(?<!\d)(' + ys + r')\s*[–—\-]\s*((?:19|20)\d{2})\s+(?:B\.?Sc|B\.?A\.|B\.?S\.|M\.?Sc|M\.?A\.|Ph\.?D|Doctor|Bachelor|Master|University|College)', re.I)
    for m in range_pat.finditer(q):
        a, b = int(m.group(1)), int(m.group(2))
        if 1 <= b - a <= 12:
            return True, f'官方就读区间证据：{m.group(0)[:60]}'

    verb_pat = r'(?:enroll(?:ed|s)?|enrol(?:led)?|entered|went\s+to\s+(?:university|college)|matriculated(?:\s+at)?|admitted(?:\s+into|\s+to)?)'
    vm = re.search(verb_pat, q, flags=re.I)
    if not vm:
        return False, '引句不含明确入学动词（enrolled/entered college, university, doctoral program 等）'

    local = q[max(0, vm.start() - 130):min(len(q), vm.end() + 90)]
    first_person = bool(re.search(r'(?<![A-Za-z])(?:I|my|me)(?![A-Za-z])', local))
    surname_self = False
    if en_surname:
        sn = re.escape(str(en_surname).strip())
        surname_self = bool(re.search(r'\b' + sn + r'\b.{0,90}?' + verb_pat, local, flags=re.I))

    if not (first_person or surname_self):
        # 防止自传/百科里 “He went to college in 1941”（指其父亲或师长）误判为本人
        return False, '缺少第一人称（I/my）或本人姓氏主语佐证，疑为亲属/他人入学经历，转人工核对原文主语'

    # 亲属语境双重防护：若“我父亲 X 年入学”而我只是代词出现
    if re.search(r'\b(?:my|his|her)\s+(?:father|mother|dad|mom)\b', local, flags=re.I):
        if not re.search(r'(?:I|my)\s+[^\n.]{0,25}enrolled', local, flags=re.I):
            return False, '入学主语指向父母亲属而非本人'

    warn = ''
    if grad_y.isdigit():
        diff = int(grad_y) - int(ys)
        if s_col == 30 and not (2 <= diff <= 8):
            warn = f'本科入学至毕业间隔 {diff} 年超出常见 3–5 年，已核原文区间无误请保留证据'
        elif s_col == 42 and not (2 <= diff <= 12):
            warn = f'博士入学至授位间隔 {diff} 年偏长，请在 notes 注明'
    return True, ('官方原文入学证据有效' + (f'（提示：{warn}）' if warn else ''))


def award_quote_is_self(quote, award_en_regex, en_surname=''):
    """判断引句中的奖项是否属于本人（防止把自传里提到的导师/对手如 Atiyah 的奖算到传主头上）。"""
    q = re.sub(r'\s+', ' ', str(quote or '')).strip()
    m = re.search(award_en_regex, q, flags=re.I)
    if not m:
        return False
    # 亲属或他人归属直接拦截（除非第一人称明确说我得了该奖）
    if re.search(r'\b(?:his|her)\s+(?:father|mother|brother|colleague|friend|mentor)\b', q, flags=re.I):
        if not re.search(r'\bI\s+(?:was\s+awarded|received|won)\b', q):
            return False
    first_person_win = bool(re.search(r'\bI\s+(?:[^.]{0,50}\s)?(?:was\s+awarded|received|won|earned)\b', q))
    surname_win = bool(en_surname and re.search(r'\b' + re.escape(str(en_surname).strip()) + r'\b.{0,80}\b(?:received|was\s+awarded|won|earned)\b', q, flags=re.I))
    cv_bullet = bool(re.match(r'^\s*(?:19|20)\d{2}\s+(?:Co-recipient|Recipient|Awarded|Winner)?\s*[^.]{0,90}(?:Prize|Medal|Award)\b', q)
                   and not re.search(r'^\s*(?:19|20)\d{2}.*\b(?:he|his|she|her)\b', q[:80], flags=re.I))
    return bool(first_person_win or surname_win or cv_bullet)


def format_award_item_23(zh_name, year, tier, existing=''):
    """生成带分层标签的奖项条目："{层级}：{奖名}（{年份}）"；追加到已有 23 列时不覆盖原文，重名不重复追加。"""
    zh, yr, tr = str(zh_name or '').strip(), str(year or '').strip(), str(tier or '').strip()
    ex = str(existing or '').strip()
    if tr not in AWARD_TIERS:
        raise ValueError(f'层级须为 {AWARD_TIERS} 之一')
    if not zh or not re.fullmatch(r'(?:19|20)\d{2}', yr):
        raise ValueError('奖名与四位年份不能为空')
    if zh[:4] in ex:
        return ex
    item = f'{tr}：{zh}（{yr}）'
    return f'{item}；{ex}' if ex else item


def format_facility_item(zh_name, en_name, relation):
    """大科学装置条目：中文装置名（English）——本人与装置关系；关系必须含明确角色关键词。"""
    zh, en, rel = str(zh_name or '').strip(), str(en_name or '').strip(), re.sub(r'\s+', ' ', str(relation or '').strip())
    if not zh or not en:
        raise ValueError('大科学装置中文名与英文名均须写明')
    if len(rel) < 8 or not re.search(r'主任|首席|发起|研制|研发|建造|建设|领导|观测|使用|成员|贡献|运行|设计', rel):
        raise ValueError('必须写明有证据支撑的具体“本人与装置关系”（如首席研究员、共同发起人、探测器研制、观测用户等），空泛关系不写')
    return f'{zh}（{en}）——{rel}'


def orcid_checksum_ok(oid):
    s = str(oid or '').strip().upper()
    if not re.fullmatch(r'\d{4}-\d{4}-\d{4}-\d{3}[\dX]', s):
        return False
    digits = s.replace('-', '')
    total = 0
    for ch in digits[:-1]:
        total = (total + int(ch)) * 2
    res = (12 - (total % 11)) % 11
    return ('X' if res == 10 else str(res)) == digits[-1]


def self_test():
    # 1. 含括号与尖括号 DOI 完整提取
    t1 = 'DOI: 10.1016/0378-1119(88)90495-7\nDOI: 10.1175/1520-0469(1967)024<0241:teotaw>2.0.co;2。\nDOI: 10.1002/1615-4169(20010330)343:3<227::aid-adsc227>3.0.co;2-x'
    # 0. DOI 列表切分：内部 ;2 不能被当作分隔符切断
    d_list = split_doi_list('10.1175/1520-0469(1967)024<0241:teotaw>2.0.co;2; 10.1016/0378-1119(88)90495-7')
    assert d_list == ['10.1175/1520-0469(1967)024<0241:teotaw>2.0.co;2', '10.1016/0378-1119(88)90495-7'], d_list
    d_list2 = split_doi_list('10.1175/1520-0469(1967)024<0241:teotaw>2.0.co;2;10.1016/0378-1119(88)90495-7')
    assert d_list2 == d_list, d_list2

    ds = extract_dois(t1)
    assert '10.1016/0378-1119(88)90495-7' in ds, ds
    assert '10.1175/1520-0469(1967)024<0241:teotaw>2.0.co;2' in ds, ds
    assert '10.1002/1615-4169(20010330)343:3<227::aid-adsc227>3.0.co;2-x' in ds, ds

    # 2. 工作地与 HTML 实体
    assert validate_workplace_63('奥赛（Orsay），法国')
    assert validate_workplace_63('塞格德（Szeged），匈牙利')
    assert not validate_workplace_63('Orsay，法国')
    assert clean_html_entities('Universit&eacute; Paris-Sud') == 'Université Paris-Sud'

    # 3. 机构类型与歧义
    assert validate_institution_type_59('大学') and not validate_institution_type_59('高校')
    defer_m, _ = institution_type_defer_check('3Com 创始人；加州大学', '3Com Corporation; University of Texas at Austin')
    assert defer_m, '梅特卡夫企业+高校应转人工'
    defer_y, _ = institution_type_defer_check('Asahi Kasei Corporation；Meijo University', '旭化成；名城大学')
    assert defer_y, '吉野彰企业+高校并列应转人工'
    defer_ok, _ = institution_type_defer_check('纽约大学与法国高等科学研究所', 'New York University; IHES')
    assert not defer_ok, '同高教领域并列不应误报歧义'

    # 4. 入学年份正反例
    ok, _ = validate_enrollment_year(30, '1981', 'I enrolled in Pomona College in the fall of 1981.', grad_year='1985')
    assert ok
    ok, _ = validate_enrollment_year(30, '1981', 'I went to university in 1981 and studied philosophy and economics.', grad_year='1984')
    assert ok
    ok, _ = validate_enrollment_year(30, '1978', 'In the fall of 1978, following a year and some months of full-time work, I enrolled at Oberlin College.', grad_year='1982')
    assert ok
    ok, _ = validate_enrollment_year(30, '1969', '1969–1972 BSc (Honors) Biological Sciences, University of East Anglia', grad_year='1972')
    assert ok
    ok, _ = validate_enrollment_year(42, '1973', '1973–1977 PhD Biochemistry, King\'s College, University of London', grad_year='1977')
    assert ok
    ok, _ = validate_enrollment_year(42, '1961', 'I entered the doctoral program in 1961 at Harvard Business School.', grad_year='1963')
    assert ok
    # 反例：戴蒙德父亲入学 1941（第三人称 He 无本人姓氏）
    ok, _ = validate_enrollment_year(30, '1941', 'My father finished high school early. He went to college in 1941 and graduated later.', grad_year='1963')
    assert not ok, '父辈 He went to college 1941 必须被拦截'
    # 反例：进入政府工作
    ok, _ = validate_enrollment_year(42, '1975', 'After college he entered government service in 1975.', en_surname='Wilson')
    assert not ok, 'entered government service 必须拦截'
    # 反例：毕业减学制反推句（引句只有毕业年而无入学动词）
    ok, _ = validate_enrollment_year(30, '1980', 'She graduated from Harvard University with a B.A. in 1984.', grad_year='1984')
    assert not ok, '仅毕业年不能反推入学年'

    # 5. 奖项分层与主语归属
    assert format_award_item_23('拉斯克临床医学研究奖', '2000', '国际大奖') == '国际大奖：拉斯克临床医学研究奖（2000）'
    assert format_award_item_23('克拉福德奖', '2018', '国际大奖', '2015年富兰克林研究所奖章') == '国际大奖：克拉福德奖（2018）；2015年富兰克林研究所奖章'
    # 彭罗斯自传中提到阿蒂亚获奖
    atiyah_q = 'He would subsequently become Sir Michael Francis Atiyah OM FRS, winner of the 1966 Fields Medal and later the Abel Prize in 2004.'
    assert not award_quote_is_self(atiyah_q, r'\bAbel Prize\b', 'Penrose'), '阿蒂亚的奖不得算到彭罗斯'
    manabe_q = 'In 2018, Manabe received the Crafoord Prize in Geosciences jointly with Susan Solomon.'
    assert award_quote_is_self(manabe_q, r'\bCrafoord Prize\b', 'Manabe')

    # 6. 大科学装置关系
    it = format_facility_item('冰立方中微子天文台', 'IceCube Neutrino Observatory', '首席研究员兼联合发言人')
    assert it.startswith('冰立方中微子天文台（IceCube Neutrino Observatory）——')
    try:
        format_facility_item('激光干涉引力波天文台', 'LIGO', '')
        raise AssertionError('空关系应报错')
    except ValueError:
        pass

    # 7. ORCID 校验
    assert orcid_checksum_ok('0000-0001-7550-2855')
    assert not orcid_checksum_ok('0000-0001-7550-2854')

    return True


if __name__ == '__main__':
    if '--self-test' in sys.argv:
        self_test()
        print(json.dumps({'ok': True, 'message': 'field_gates.py 全部单元自检通过'}, ensure_ascii=False))
