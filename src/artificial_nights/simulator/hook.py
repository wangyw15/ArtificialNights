#!/usr/bin/env python3
"""干员增量行为钩子基类与静态注册/查询入口（OperatorHook.get / OperatorHook.register），配合 simulator/operator/ 下的干员子类提供最小增量覆写。"""

import importlib
from abc import abstractmethod
from typing import Any


class OperatorHook:
    """干员增量行为钩子基类；所有方法默认空操作，未覆写部分由通用数据驱动引擎处理。"""

    @property
    @abstractmethod
    def name(self) -> str:
        raise ValueError("")

    @property
    @abstractmethod
    def char_id(self) -> str:
        raise ValueError("")

    def on_init(self, op: Any) -> None:
        pass

    def on_activate_skill(self, op: Any) -> bool:
        """返回 True 表示钩子已完全接管技能开启后的特殊状态初始化。"""
        return False

    def modify_atk_mul(self, op: Any, ops_alive: list[Any] | None) -> float:
        return 0.0

    def modify_incoming_damage(
        self,
        op: Any,
        dmg: float,
        dmg_type: str,
        attacker: dict[str, Any] | None,
        ops_alive: list[Any],
    ) -> float:
        return dmg

    def on_damage_taken(
        self,
        op: Any,
        dmg: float,
        dmg_type: str,
        attacker: dict[str, Any] | None,
        ops_alive: list[Any],
        reflect_ranged: bool,
    ) -> None:
        pass

    def on_tick(self, op: Any, sim: Any, dt: float) -> None:
        pass

    def on_enemy_tick(
        self, op: Any, enemy: dict[str, Any], sim: Any, dt: float
    ) -> None:
        pass

    def modify_enemy_speed(self, op: Any, enemy: dict[str, Any], sim: Any) -> float:
        return 1.0

    def on_pre_attack_tick(
        self,
        op: Any,
        sim: Any,
        dt: float,
        rng: set[tuple[int, int]],
        atk_val: float,
        interval: float,
    ) -> bool:
        """在攻击 CD 判定之前执行（如蕾缪安 S2 瞄准读条）；返回 True 表示本帧跳过常规攻击。"""
        return False

    def custom_attack(
        self,
        op: Any,
        sim: Any,
        rng: set[tuple[int, int]],
        atk_val: float,
        interval: float,
    ) -> bool:
        """返回 True 表示钩子接管本次攻击/治疗结算；返回 False 自动回落通用数据驱动引擎。"""
        return False

    _prebuilt_hooks: dict[str, OperatorHook] = {}
    _hooks: dict[str, OperatorHook] = {}

    @staticmethod
    def load_prebuilt_hooks():
        if __package__:
            importlib.import_module(".operator", __package__)
        for hook in OperatorHook.__subclasses__():
            instance = hook()
            OperatorHook._prebuilt_hooks[instance.char_id] = instance

    @staticmethod
    def get(char_id: str) -> OperatorHook | None:
        if len(OperatorHook._prebuilt_hooks) == 0:
            OperatorHook.load_prebuilt_hooks()

        if hook := OperatorHook._hooks.get(char_id):
            return hook

        if hook := OperatorHook._prebuilt_hooks.get(char_id):
            return hook

    @staticmethod
    def register(char_id: str, hook: OperatorHook) -> None:
        """动态注册或覆盖指定干员（charId）的增量行为钩子。"""
        OperatorHook._hooks[char_id] = hook
