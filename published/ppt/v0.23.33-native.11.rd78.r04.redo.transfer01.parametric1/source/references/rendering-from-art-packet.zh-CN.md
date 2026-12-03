# 用当前 Art 专业包渲染

原生交接已经在发布 Art 包以前核过 Copy 图与完整 Logic 报告。Art 的渲染可以从角色包中取得已验证的本地 Copy 图及页序，避免重新打开上游正文。命令示例使用当前工具和当前目录的文件。

```bash
python scripts/render_native_preview.py prototype.pptx \
  --art-packet professional-input.json --directory native-preview \
  --font-file /task/font.ttf --font-family STKaiti --fontconfig /task/fontconfig.conf
```

角色包指定的本地图要同字节，实际渲染仍核对页数和 ID。跟踪五页可编辑原生内容、字体、真实页图和同版 PDF。旧的全图校验入口仍用于有完整来源授权的步骤，照常核查来源原文。
