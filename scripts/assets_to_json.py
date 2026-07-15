#!/usr/bin/env python3
"""
assets_to_json.py - 将资产拆解 Markdown 转换为 JSON 文件

用法:
  python3 assets_to_json.py <assets_dir>

MD 格式:
  # 《剧本名称》全资产拆解

  ## 配置信息
  - **画面画风**：
  - **题材与时代背景**：
  - **全局参考提示词**：
  - **资产范围**：

  ## ===== 场景资产 =====
  **【场景 N】场景名** 简介（场景定位，氛围，与人物关系）
  提示词-纯场景版（写入json）
  [纯场景版提示词，可多行]
  提示词-含人物版
  [含人物版提示词，可多行]

  ## ===== 人物资产 =====
  **【人物 N】人物名** 简介（主角或反派，性格）
  提示词
  [提示词，可多行]

  ## ===== 道具资产 =====
  **【道具 N】道具名** 简介（功能，与人物关系）
  提示词
  [提示词，可多行]

JSON 格式参照末日超市项目:
  - 顶层: next_{type}_id (计数器) + {type_plural} (数组)
  - 每项: name, brief, description, alias, show_in_main, ref_type, reference_items, {type}_id
  - 增量更新: 同名跳过，新项追加，ID 从 next_{type}_id 续递
"""

import json
import os
import re
import sys


def strip_bold(text):
    """去除整段或行首加粗标记，便于匹配。"""
    s = text.strip()
    whole = re.match(r'^\*\*(.+?)\*\*$', s)
    if whole:
        return whole.group(1).strip()
    return re.sub(r'^\*\*(.+?)\*\*', r'\1', s).strip()


def normalize_section_heading(line):
    """将 Markdown 标题或旧分隔符规整为区块名。"""
    s = line.strip()
    s = re.sub(r'^#{1,6}\s*', '', s).strip()
    s = re.sub(r'\s*#+$', '', s).strip()
    s = re.sub(r'^=+\s*', '', s).strip()
    s = re.sub(r'\s*=+$', '', s).strip()
    return s


def detect_section(line):
    """返回 'config' | 'scene' | 'character' | 'prop' | None。"""
    heading = normalize_section_heading(line)
    if not heading:
        return None
    if heading == '配置信息':
        return 'config'
    if '场景资产' in heading or heading.startswith('A.'):
        return 'scene'
    if '人物资产' in heading or '角色资产' in heading or heading.startswith('B.'):
        return 'character'
    if '道具资产' in heading or heading.startswith('C.'):
        return 'prop'
    return None


def is_section_boundary(line):
    """判断是否到达新的 Markdown 区块标题或旧分隔线。"""
    s = line.strip()
    if re.match(r'^#{1,6}\s+', s):
        return True
    if re.match(r'^=+.+?=+$', s):
        return True
    return False


def normalize_marker(line):
    """规整提示词标记，兼容加粗、中文冒号和旧标记。"""
    s = strip_bold(line).strip()
    return re.sub(r'[：:]\s*$', '', s)


def is_pure_scene_marker(line):
    marker = normalize_marker(line)
    return (
        marker.startswith('提示词-纯场景版')
        or marker.startswith('提示词--纯场景版')
        or marker.startswith('七层结构提示词--纯场景版')
    )


def is_people_scene_marker(line):
    marker = normalize_marker(line)
    return (
        marker.startswith('提示词-含人物版')
        or marker.startswith('提示词--含人物版')
        or marker.startswith('七层结构提示词--含人物版')
    )


def is_single_prompt_marker(line):
    marker = normalize_marker(line)
    return (
        marker == '提示词'
        or marker.startswith('【中文AI提示词】')
    )


def is_any_prompt_marker(line):
    return is_pure_scene_marker(line) or is_people_scene_marker(line) or is_single_prompt_marker(line)


def collect_prompt(lines, start_idx):
    """从标记下一行收集提示词，直到下一个标记、资产标题或区块标题。"""
    collected = []
    i = start_idx
    while i < len(lines):
        l = lines[i].strip()
        if parse_title_line(l) or is_section_boundary(l) or is_any_prompt_marker(l):
            break
        if l.startswith('自检') or l.startswith('- [ ]') or l == '---':
            break
        collected.append(lines[i].rstrip())
        i += 1

    while collected and not collected[0].strip():
        collected.pop(0)
    while collected and not collected[-1].strip():
        collected.pop()

    return '\n'.join(collected).strip(), i


def parse_title_line(line):
    """
    解析标题行，提取类型、序号、名称、简介
    支持加粗格式: **【场景 N】名称** 简介（括号内详细简介）
    支持普通格式: 【场景 N】名称 简介（括号内详细简介）
    返回: (type, number, name, brief) 或 None
    """
    s = line.strip()

    bold = re.match(r'^\*\*【(场景|人物|角色|道具)\s+(\d+)】\s*(.+?)\*\*\s*(.*)$', s)
    if bold:
        asset_type = bold.group(1)
        number = int(bold.group(2))
        name = bold.group(3).strip()
        brief_raw = bold.group(4).strip()
        if asset_type == '角色':
            asset_type = '人物'
        brief = extract_brief(brief_raw)
        return asset_type, number, name, brief

    m = re.match(r'^【(场景|人物|角色|道具)\s+(\d+)】\s*(.+)', strip_bold(s))
    if not m:
        return None
    asset_type = m.group(1)  # '场景' | '人物' | '角色' | '道具'
    number = int(m.group(2))
    rest = m.group(3).strip()
    if asset_type == '角色':
        asset_type = '人物'

    parts = rest.split(None, 1)
    name = parts[0].strip()
    brief = extract_brief(parts[1].strip() if len(parts) > 1 else '')

    return asset_type, number, name, brief


def extract_brief(text):
    """从标题行尾部提取简介，兼容 `简介（...）` 与 `（...）`。"""
    s = text.strip()
    if not s:
        return ''
    s = re.sub(r'^简介\s*[:：,，]?\s*', '', s)
    if (s.startswith('（') and s.endswith('）')) or (s.startswith('(') and s.endswith(')')):
        s = s[1:-1].strip()
    return s


def parse_md_file(md_path):
    """解析资产 MD 文件，提取场景、角色、道具三类资产"""
    with open(md_path, 'r', encoding='utf-8') as f:
        lines = f.read().split('\n')

    scenes = []
    characters = []
    props = []

    i = 0
    current_section = None  # 'scene' | 'character' | 'prop'

    while i < len(lines):
        line = lines[i]
        stripped = line.strip()

        # 检测 section 切换（支持新版 Markdown 标题和旧 ===== 语法）
        section = detect_section(stripped)
        if section:
            current_section = None if section == 'config' else section
            i += 1
            continue

        if stripped.startswith('# '):
            i += 1
            continue

        # 检测资产卡标题行
        title = parse_title_line(stripped)
        if title and current_section:
            asset_type, number, name, brief = title

            # 根据标题行中的类型词自动切换 section
            if asset_type == '场景':
                current_section = 'scene'
            elif asset_type == '人物':
                current_section = 'character'
            elif asset_type == '道具':
                current_section = 'prop'

            if current_section == 'scene':
                # 场景卡：找两个提示词
                prompt_pure = ''
                prompt_people = ''
                i += 1
                while i < len(lines):
                    l = lines[i].strip()
                    if is_pure_scene_marker(l):
                        prompt_pure, i = collect_prompt(lines, i + 1)
                        continue
                    elif is_people_scene_marker(l):
                        prompt_people, i = collect_prompt(lines, i + 1)
                        continue
                    elif parse_title_line(l):
                        break
                    elif is_section_boundary(l):
                        break
                    i += 1

                # 纯场景版优先写入 JSON description
                prompt = prompt_pure or prompt_people
                if name and prompt:
                    scenes.append({
                        'name': name,
                        'brief': brief,
                        'prompt': prompt,
                    })

            elif current_section == 'character':
                # 人物卡：找一个提示词
                prompt = ''
                i += 1
                while i < len(lines):
                    l = lines[i].strip()
                    if is_single_prompt_marker(l):
                        prompt, i = collect_prompt(lines, i + 1)
                        break
                    elif parse_title_line(l):
                        break
                    elif is_section_boundary(l):
                        break
                    i += 1

                if name and prompt:
                    characters.append({
                        'name': name,
                        'brief': brief,
                        'prompt': prompt,
                    })

            elif current_section == 'prop':
                # 道具卡：找一个提示词
                prompt = ''
                i += 1
                while i < len(lines):
                    l = lines[i].strip()
                    if is_single_prompt_marker(l):
                        prompt, i = collect_prompt(lines, i + 1)
                        break
                    elif parse_title_line(l):
                        break
                    elif is_section_boundary(l):
                        break
                    i += 1

                if name and prompt:
                    props.append({
                        'name': name,
                        'brief': brief,
                        'prompt': prompt,
                    })

            continue

        i += 1

    return scenes, characters, props


def load_existing_json(json_path, arr_key, counter_key):
    """加载已有的 JSON 文件，返回 (data_dict, existing_names)"""
    if not os.path.exists(json_path):
        return None, set()
    with open(json_path, 'r', encoding='utf-8') as f:
        data = json.load(f)
    existing_names = set()
    for item in data.get(arr_key, []):
        existing_names.add(item.get('name', ''))
    return data, existing_names


def build_json(new_items, item_type, json_path):
    """
    构建/更新 JSON 数据
    item_type: 'location' | 'character' | 'item'
    """
    if item_type == 'location':
        arr_key = 'locations'
        id_field = 'location_id'
        counter_key = 'next_location_id'
        has_voice = False
    elif item_type == 'character':
        arr_key = 'characters'
        id_field = 'character_id'
        counter_key = 'next_character_id'
        has_voice = True
    else:  # item
        arr_key = 'items'
        id_field = 'item_id'
        counter_key = 'next_item_id'
        has_voice = False

    # 加载已有 JSON
    existing_data, existing_names = load_existing_json(json_path, arr_key, counter_key)

    if existing_data is not None:
        existing_items = existing_data.get(arr_key, [])
        next_id = existing_data.get(counter_key, len(existing_items) + 1)
    else:
        existing_items = []
        next_id = 1

    # 追加新资产（跳过同名已存在的）
    added = 0
    skipped = 0
    for item in new_items:
        name = item['name']
        if name in existing_names:
            skipped += 1
            continue

        if has_voice:
            new_entry = {
                'name': name,
                'brief': item.get('brief', ''),
                'description': item['prompt'],
                'alias': name,
                'show_in_main': False,
                'voice_id': None,
                'ref_type': 'image',
                'reference_items': [],
            }
        else:
            new_entry = {
                'name': name,
                'brief': item.get('brief', ''),
                'description': item['prompt'],
                'alias': name,
                'show_in_main': True,
                'ref_type': 'image',
                'reference_items': [],
            }

        new_entry[id_field] = str(next_id)
        next_id += 1
        existing_items.append(new_entry)
        existing_names.add(name)
        added += 1

    result = {
        counter_key: next_id,
        arr_key: existing_items,
    }
    return result, added, skipped


def main():
    if len(sys.argv) < 2:
        print("用法: python3 assets_to_json.py <assets_dir>")
        print("示例: python3 assets_to_json.py /path/to/project/assets")
        sys.exit(1)

    assets_dir = sys.argv[1]
    if not os.path.isdir(assets_dir):
        print(f"错误: 目录不存在: {assets_dir}")
        sys.exit(1)

    # 查找 MD 文件
    md_files = []
    for f in os.listdir(assets_dir):
        if f.endswith('.md') and ('资产' in f or 'asset' in f.lower()):
            md_files.append(os.path.join(assets_dir, f))

    if not md_files:
        print(f"错误: 在 {assets_dir} 中未找到资产 MD 文件")
        sys.exit(1)

    # 解析所有 MD 文件
    all_scenes = []
    all_characters = []
    all_props = []

    for md_path in md_files:
        print(f"解析: {os.path.basename(md_path)}")
        scenes, characters, props = parse_md_file(md_path)
        all_scenes.extend(scenes)
        all_characters.extend(characters)
        all_props.extend(props)
        print(f"  场景 {len(scenes)} | 人物 {len(characters)} | 道具 {len(props)}")

    print()

    # 生成/更新 JSON
    results = [
        ('location', 'locations.json', all_scenes),
        ('character', 'characters.json', all_characters),
        ('item', 'items.json', all_props),
    ]

    for item_type, json_filename, new_items in results:
        json_path = os.path.join(assets_dir, json_filename)

        # 过滤空项
        new_items = [item for item in new_items if item.get('name') and item.get('prompt')]

        if not new_items and not os.path.exists(json_path):
            print(f"跳过 {json_filename}: 无数据")
            continue

        data, added, skipped = build_json(new_items, item_type, json_path)

        with open(json_path, 'w', encoding='utf-8') as f:
            json.dump(data, f, ensure_ascii=False, indent=2)

        arr_key = 'locations' if item_type == 'location' else 'characters' if item_type == 'character' else 'items'
        counter_key = 'next_location_id' if item_type == 'location' else 'next_character_id' if item_type == 'character' else 'next_item_id'
        total = len(data.get(arr_key, []))
        counter_val = data.get(counter_key)
        print(f"✅ {json_filename}: 新增 {added} | 跳过(已存在) {skipped} | 总计 {total} | {counter_key}={counter_val}")

    print(f"\n完成。JSON 文件已写入: {assets_dir}")


if __name__ == '__main__':
    main()
