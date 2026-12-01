# Player Character: Thalia (Young Copper Dragon)

- **ID**: `pc-001`
- **True Nature**: Late-young Copper Dragon (90+ years old) with early shapechange (HR-001).
- **Public Identity**: Moon-elf owner of the Copper Cup Tavern (silver hair, green eyes, appears in her twenties).
- **Class & Feats**: 4th-level Draconic Sorcerer; War Caster; Metamagic: Transmuted Spell, Subtle Spell.
- **Spellcasting**: Spell Attack +6, Spell Save DC 14; Slots 4/3 (1st/2nd); Sorcery Points 4/4; Innate Sorcery 2/2.
  - Cantrips: Prestidigitation, Minor Illusion, Mage Hand, Acid Splash, Sorcerous Burst
  - 1st-level: Shield, Chromatic Orb (Draconic), Command (Draconic)
  - 2nd-level: Suggestion, Invisibility, Knock, See Invisibility, Misty Step, Web, Alter Self (Draconic), Dragon's Breath (Draconic)

## Combat Card (Engine)

<!-- combat -->
```yaml
Thalia:
  心智: {智: 16, 感: 13, 魅: 16}
  专注优势: true
  借机攻击: 自动
  法术:
    熟练: 3
    列表:
      Sorcerous Burst: {环: 0, 射程: 120, 方式: 攻击, 伤害: 1d8, 选类型: [酸蚀, 寒冷, 火焰, 闪电, 毒素, 心灵, 雷鸣], 爆骰: 3}
      Prestidigitation: {环: 0, 射程: 10, 方式: 辅助}
      Minor Illusion: {环: 0, 射程: 30, 方式: 辅助}
      Mage Hand: {环: 0, 射程: 30, 方式: 辅助}
      Chromatic Orb: {来源: 龙脉, 环: 1, 射程: 90, 方式: 攻击, 伤害: 3d8, 升环: 1d8, 选类型: [酸蚀, 寒冷, 火焰, 闪电, 毒素, 雷鸣], 跳弹: true}
      Command: {来源: 龙脉, 环: 1, 射程: 60, 方式: 豁免, 豁免: 感, 状态: Commanded, 持续: 目标 下回合结束}
      Shield: {环: 1, 射程: 自身, 施法时间: 反应, 方式: 自身, 状态: Shield, ac: 5, 持续: Thalia 下回合开始}
      Suggestion: {环: 2, 射程: 30, 方式: 豁免, 豁免: 感, 状态: Charmed (Suggestion), 专注: true}
      Invisibility: {环: 2, 射程: 触碰, 方式: 辅助, 专注: true}
      Knock: {环: 2, 射程: 60, 方式: 辅助}
      See Invisibility: {环: 2, 射程: 自身, 方式: 辅助}
      Misty Step: {环: 2, 射程: 自身, 施法时间: 附赠, 传送: 30, 方式: 辅助}
      Web: {环: 2, 射程: 60, 方式: 辅助, 豁免: 敏, 状态: Restrained (Web), 专注: true}
      Alter Self: {来源: 龙脉, 环: 2, 射程: 自身, 方式: 辅助, 专注: true}
      "Dragon's Breath": {来源: 龙脉, 环: 2, 选类型: [酸蚀, 寒冷, 火焰, 闪电, 毒素], 射程: 触碰, 方式: 辅助, 专注: true}
  形态:
    dragon:
      别名: [Copper Dragon]
      体型: 大型
      体质: 17
      力量: 19
      感官: {盲视: 30, 黑暗视觉: 120}
      技能: {欺瞒: 6, 察觉: 7, 隐匿: 4, 奥秘: 6, 洞悉: 4}
      被动察觉: 17
      速度: {走: 40, 攀: 40, 飞: 80}
      ac: 17
      先攻: 4
      豁免: {力: 4, 敏: 4, 体: 6, 智: 3, 感: 4, 魅: 6}
      免疫: [酸蚀]
      攻击次数: 3
      攻击:
        Rend: {命中: 7, 伤害: 2d10+4, 类型: 挥砍, 触及: 10}
      吐息:
        Acid Breath: {射程: 40, 动作: 动作, 充能: true, 豁免: 敏, 伤害: 9d8, 类型: 酸蚀, 半伤: true}
        Slowing Breath: {射程: 30, 动作: 攻击, 豁免: 体}
    elf:
      别名: [Elf]
      体型: 中型
      体质: 10
      力量: 10
      感官: {黑暗视觉: 60}
      技能: {奥秘: 6, 洞悉: 4}
      速度: {走: 30}
      ac: 13
      先攻: 0
      豁免: {力: 0, 敏: 0, 体: 3, 智: 3, 感: 4, 魅: 6}
      攻击:
        Dagger: {命中: 3, 伤害: 1d4, 类型: 穿刺, 触及: 5, 射程: 20/60}
```
