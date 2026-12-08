// UiPress - бот нажимает кнопку uGUI как игрок (навык game-build-check, сценарии menu, full, -smoke).
// Луч EventSystem в центр кнопки: если сверху другой объект (затемнение, пустая панель, чужой холст),
// нажатия нет и в лог идёт ошибка - так ловится меню, которое видно, но не нажимается.
// Button.onClick.Invoke() для проверки не годится: он нажимает и закрытую кнопку.
using System.Collections.Generic;
using UnityEngine;
using UnityEngine.EventSystems;
using UnityEngine.UI;

namespace GameCheck
{
    public static class UiPress
    {
        /// <summary>Кнопка по имени объекта или по тексту на ней (Text, TextMeshPro - любой компонент со свойством text).</summary>
        public static Button Find(string nameOrText)
        {
            foreach (var b in Object.FindObjectsByType<Button>(FindObjectsSortMode.None))
            {
                if (!b.isActiveAndEnabled || !b.interactable) continue;
                if (b.name == nameOrText) return b;
                foreach (var c in b.GetComponentsInChildren<Component>())
                {
                    if (c == null || !c.GetType().Name.Contains("Text")) continue;
                    var p = c.GetType().GetProperty("text");
                    if (p != null && p.GetValue(c) is string s && s.Trim() == nameOrText) return b;
                }
            }
            return null;
        }

        /// <summary>Нажать. true - нажали; false - кнопки нет или её закрывает другой объект (пишется ошибка).</summary>
        public static bool Click(string nameOrText)
        {
            var b = Find(nameOrText);
            if (b == null) { Debug.LogError($"[UiPress] нет активной кнопки '{nameOrText}'"); return false; }
            var es = EventSystem.current;
            if (es == null) { Debug.LogError("[UiPress] на сцене нет EventSystem - меню мышью не нажать"); return false; }
            var rt = (RectTransform)b.transform;
            var canvas = b.GetComponentInParent<Canvas>().rootCanvas;
            Camera cam = canvas.renderMode == RenderMode.ScreenSpaceOverlay ? null : canvas.worldCamera;
            Vector2 pos = RectTransformUtility.WorldToScreenPoint(cam, rt.TransformPoint(rt.rect.center));
            var ped = new PointerEventData(es) { position = pos, button = PointerEventData.InputButton.Left };
            var hits = new List<RaycastResult>();
            es.RaycastAll(ped, hits);
            if (hits.Count == 0) { Debug.LogError($"[UiPress] луч в '{nameOrText}' ({pos}) ничего не задел: нет GraphicRaycaster или кнопка за экраном"); return false; }
            var top = hits[0].gameObject;
            if (!top.transform.IsChildOf(b.transform))
            {
                Debug.LogError($"[UiPress] кнопку '{nameOrText}' закрывает '{Path(top.transform)}'");
                return false;
            }
            ped.pointerPressRaycast = hits[0]; ped.pointerCurrentRaycast = hits[0];
            ExecuteEvents.ExecuteHierarchy(top, ped, ExecuteEvents.pointerDownHandler);
            ExecuteEvents.ExecuteHierarchy(top, ped, ExecuteEvents.pointerUpHandler);
            ExecuteEvents.ExecuteHierarchy(top, ped, ExecuteEvents.pointerClickHandler);
            GameCheckLog.Event("ui_click", "button", nameOrText);
            return true;
        }

        static string Path(Transform t) => t.parent == null ? t.name : Path(t.parent) + "/" + t.name;
    }
}
