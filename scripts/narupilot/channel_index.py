"""One generated, cross-channel index. Source selection and published refs are distinct."""
import json

from patch_stack import ROOT, ancestor, baselines, catalog, files, git, oid, read, require, selected
from prepare_update import blob, commit, write_tree
from publish import FIELDS, manifest, verify_commit

INDEX = "docs/patches/channels.md"
URL = "https://github.com/narupilot/opendbc"
MESSAGE = "Sync protected channel selections "


def published(ref, source, channel):
  entry = json.loads(git("show", "-s", "--format=%B", ref))
  inputs = {k:entry[k] for k in FIELDS}
  require(entry == manifest(inputs, "") and channel == entry["channel"] and
          oid("refs/tags/"+entry["tag"]) == ref and ancestor(entry["source"], source),
          "unrelated release, tag or source")
  verify_commit(inputs, ref)
  return entry


def render(dev, main, installed_dev, installed_main):
  lines = ["# 채널별 패치와 배포 기록", "",
           "보호 소스의 선택과 라이브러리 배포 커밋을 따로 표시합니다. 본체 설치 여부는 본체의 고정 gitlink로 확인합니다.",
           "이 파일은 수용 작업에서 생성하며 수동으로 수정하지 않습니다.", ""]
  for channel, source, ref in (("dev", dev, installed_dev), ("stable", main, installed_main)):
    release = published(ref, source, channel)
    baseline = baselines(source)[channel]
    lines.extend([f"## {channel.title()}", "",
                  f"- 선택 기준선 [{baseline['base'][:12]}](https://github.com/sunnypilot/opendbc/commit/{baseline['base']})",
                  f"- 연결된 본체 원본 [{baseline['parent_source'][:12]}](https://github.com/sunnypilot/sunnypilot/commit/{baseline['parent_source']})",
                  f"- [배포 커밋 {ref[:12]}]({URL}/commit/{ref}) · [릴리스]({URL}/releases/tag/{release['tag']})",
                  f"- 배포 기준선 `{release['base'][:12]}` · 본체 원본 `{release['parent_source'][:12]}`",
                  "", "| 패치 | 선택 | 배포 |", "|---|---|---|"])
    rows = catalog(source)
    active, installed = (selected(catalog(r), read(r, ROOT+channel+".series").decode(), channel)
                         for r in (source, release["source"]))
    for key in dict.fromkeys(active+installed):
      lines.append(f"| [{key}](../../{ROOT}{rows[key]['file']}) | {'✓' if key in active else '—'} | {'✓' if key in installed else '—'} |")
    if not active and not installed:
      lines.append("| 없음 | — | — |")
    lines.append("")
  return "\n".join(lines).encode()


def current():
  return tuple(oid("origin/"+branch) for branch in ("main-source", "dev", "main"))


def build(base, inputs, predecessor=None):
  data = render(base, *inputs)
  rows = files(base)
  content = blob(data)
  if rows.get(INDEX) == content:
    return None
  rows[INDEX] = content
  return commit(write_tree(rows), [base]+([predecessor] if predecessor else []), MESSAGE+" ".join(inputs))
