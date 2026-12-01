# Player Character: __PROTAGONIST__

- **ID**: `pc-001`
- **Class & Level**: Fighter 1 (D&D 2024 SRD 5.2.1)
- **Size**: Medium | **Speed**: 30 ft.
- **Abilities**: STR 16 (+3), DEX 14 (+2), CON 14 (+2), INT 10 (+0), WIS 12 (+1), CHA 10 (+0)
- **Proficiency Bonus**: +2 | **Saving Throws**: Strength, Constitution

## Combat Card (Engine)

<!-- combat -->
```yaml
__PROTAGONIST__:
  心智: {智: 10, 感: 12, 魅: 10}
  借机攻击: 自动
  形态:
    human:
      别名: [Human, Base]
      体型: 中型
      力量: 16
      体质: 14
      速度: {走: 30}
      ac: 16
      先攻: 2
      豁免: {力: 5, 敏: 2, 体: 4, 智: 0, 感: 1, 魅: 0}
      技能: {运动: 5, 察觉: 3}
      被动察觉: 13
      攻击:
        Longsword: {命中: 5, 伤害: 1d8+3, 类型: 挥砍, 触及: 5}
        Shortbow: {命中: 4, 伤害: 1d6+2, 类型: 穿刺, 射程: 80/320}
```
