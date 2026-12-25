from core.draw_schema import validate_draw_payload


def test_valid_and_invalid_draw_payloads():
    ok, errs, norm = validate_draw_payload({
        "beats": [
            {
                "say": "Click Export",
                "marks": [
                    {"kind": "ring", "at": {"text": "Export"}, "tone": "teal"},
                    {"kind": "note", "text": "Saves as PDF"},
                ],
            }
        ]
    })
    assert ok is True
    assert errs == []
    assert len(norm["beats"][0]["marks"]) == 2

    ok_bad, errs_bad, _ = validate_draw_payload({
        "beats": [{"say": "bad", "marks": [{"kind": "script_eval", "text": "alert(1)"}]}]
    })
    assert ok_bad is False
    assert any("unsupported kind" in e for e in errs_bad)
