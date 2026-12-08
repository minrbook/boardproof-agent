# BoardProof Agent Skill

`boardproof/` 是一个 Agent Skill：告诉宿主 AI Agent 何时调用 BoardProof、怎么读结论、哪些事不能做。

安装到 Claude Code：

```bash
mkdir -p .claude/skills
cp -R skills/boardproof .claude/skills/
```

其他支持 Skill 目录的 Agent，把 `skills/boardproof/SKILL.md` 放进各自的技能目录即可；只想要行为的，把该文件内容作为系统提示的一部分。

Skill 只描述调用方式，不内置任何判定阈值——阈值全部来自各案例的 `acceptance_spec.yaml`。
