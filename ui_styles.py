"""Gradio UI 样式常量。"""

DESKTOP_CSS = """
    #main-header { text-align: center; padding: 20px 0; background: linear-gradient(135deg, #667eea 0%, #764ba2 100%); border-radius: 10px; margin-bottom: 20px; }
    #main-title { color: white; font-size: 2em; margin: 0; }
    #main-desc { color: rgba(255,255,255,0.9); font-size: 1.1em; }
    .section-header { font-size: 1.2em; font-weight: bold; margin: 15px 0 10px 0; padding: 8px 12px; background: #f0f0f0; border-radius: 5px; border-left: 4px solid #667eea; }
    .param-group { padding: 10px; background: #fafafa; border-radius: 8px; margin-bottom: 10px; }
    .history-group { padding: 10px; background: #f9f9f9; border-radius: 8px; }
    .prompt-group { padding: 15px; background: #f5f7ff; border-radius: 8px; border: 1px solid #e0e5ff; }
    .btn-primary { background: linear-gradient(135deg, #667eea 0%, #764ba2 100%); border: none; color: white; font-weight: bold; }
    .btn-secondary { background: #6c757d; border: none; color: white; }
    .btn-danger { background: #dc3545; border: none; color: white; }
    .gallery-item img { border-radius: 8px; box-shadow: 0 2px 8px rgba(0,0,0,0.1); }
    .text-sm { font-size: 0.9em; }
    .text-gray-600 { color: #6c757d; }
"""

HEADER_HTML = """
<div id="main-header">
    <h1 id="main-title">灵感鸭 (Lingganya) API 绘图工具 v2.0</h1>
    <p id="main-desc">支持单张生成 | 批量文件夹遍历 | 参考图上传 | 历史记录管理</p>
</div>
"""
