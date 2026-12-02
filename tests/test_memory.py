"""Offline tests for remembering favourite characters between nights."""

import json
import stat
from datetime import date

import pytest

from storyteller import cli
from storyteller.memory import ProfileStore, character_key
from storyteller.pipeline import StoryPipeline, with_favorites
from tests.test_pipeline import BRIEF, FakeLLM, verdict

D1, D2, D3 = date(2026, 12, 1), date(2026, 12, 2), date(2026, 12, 3)


def test_character_keys_ignore_case_spacing_and_articles():
    assert character_key("The  Dragon") == character_key("a dragon") == "dragon"


def test_a_given_name_and_the_same_name_with_its_kind_are_one_character():
    assert character_key("Bob") == character_key("Bob the cat") == character_key("bob  The Cat") == "bob"
    assert character_key("the king of the forest") != character_key("the king of the mountain")
    assert character_key("Mama the bear") != character_key("Papa the bear")


def test_name_variants_count_together_and_keep_the_fuller_name(tmp_path):
    store = ProfileStore(tmp_path / "p.json")
    store.remember("Mia", ["Bob"], D1)
    store.remember("Mia", ["Bob the cat"], D2)
    assert store.favorites("Mia") == ["Bob the cat"]
    assert json.loads((tmp_path / "p.json").read_text())["mia"]["characters"]["bob"]["count"] == 2


def test_favourites_rank_by_nights_then_recency(tmp_path):
    store = ProfileStore(tmp_path / "p.json")
    store.remember("Mia", ["Bob the cat", "a dragon"], D1)
    store.remember("Mia", ["Bob the cat", "Alice"], D2)
    store.remember("Mia", ["Zed"], D3)
    assert store.favorites("Mia") == ["Bob the cat", "Zed", "Alice", "a dragon"]
    assert store.favorites("Mia", limit=2) == ["Bob the cat", "Zed"]


def test_a_character_counts_once_per_story_and_junk_is_skipped(tmp_path):
    store = ProfileStore(tmp_path / "p.json")
    store.remember("Mia", ["Bob", "bob", "BOB", "", "  ", "x" * 200], D1)
    assert store.favorites("Mia") == ["Bob"]
    assert json.loads((tmp_path / "p.json").read_text())["mia"]["characters"]["bob"]["count"] == 1


def test_children_are_kept_apart_and_names_are_case_insensitive(tmp_path):
    store = ProfileStore(tmp_path / "p.json")
    store.remember("Mia", ["Bob"], D1)
    store.remember("Sam", ["Rex"], D1)
    assert store.favorites("MIA") == ["Bob"] and store.favorites("sam") == ["Rex"]
    assert store.favorites("Nobody") == []


def test_forget_erases_one_child_only(tmp_path):
    store = ProfileStore(tmp_path / "p.json")
    store.remember("Mia", ["Bob"], D1)
    store.remember("Sam", ["Rex"], D1)
    assert store.forget("mia") and not store.forget("mia")
    assert store.favorites("Mia") == [] and store.favorites("Sam") == ["Rex"]


def test_file_is_private_and_a_damaged_file_is_backed_up_not_lost(tmp_path):
    path = tmp_path / "sub" / "p.json"
    store = ProfileStore(path)
    store.remember("Mia", ["Bob"], D1)
    assert stat.S_IMODE(path.stat().st_mode) == 0o600
    path.write_text("{ not json")
    assert store.favorites("Mia") == []
    assert (tmp_path / "sub" / "p.json.bak").read_text() == "{ not json"
    store.remember("Mia", ["Rex"], D2)  # keeps working afterwards
    assert store.favorites("Mia") == ["Rex"]


def test_with_favorites_adds_them_to_the_request():
    assert with_favorites("a story", None) == "a story" and with_favorites("a story", []) == "a story"
    assert "Bob the cat, Alice" in with_favorites("a story", ["Bob the cat", "Alice"])


def test_favourites_reach_intake_so_writer_and_judge_see_them():
    llm = FakeLLM([verdict()])
    StoryPipeline(llm).tell("a story", favorites=["Bob the cat"])
    assert "Bob the cat" in llm.calls[0][2]  # the intake call's user message


@pytest.mark.parametrize("text,expected", [("", []), ("none", []), ("all", [0, 1, 2]), ("1 3", [0, 2]),
                                           ("3,1", [0, 2]), ("2 2", [1]), ("0", None), ("4", None), ("bob", None)])
def test_parse_selection(text, expected):
    assert cli.parse_selection(text, 3) == expected


def test_choose_favorites_reprompts_then_returns_choice():
    answers = iter(["9", "1 2"])
    shown = []
    chosen = cli.choose_favorites("Mia", ["Bob", "Alice", "Rex"], lambda p: next(answers), shown.append)
    assert chosen == ["Bob", "Alice"] and any("Please type" in line for line in shown)
    assert cli.choose_favorites("Mia", [], lambda p: 1 / 0) == []  # nothing to offer, nothing asked


# Whole-CLI behaviour ----------------------------------------------------------


@pytest.fixture
def run_cli(monkeypatch, tmp_path):
    def run(args, inputs, brief=BRIEF, verdicts=None, added=()):
        llm = FakeLLM(verdicts or [verdict()], brief=brief, added=added)
        monkeypatch.setattr(cli, "ClaudeLLM", lambda: llm)
        answers = iter(inputs)
        monkeypatch.setattr("builtins.input", lambda prompt="": next(answers))
        code = cli.main(args + ["--profile-file", str(tmp_path / "p.json")])
        return code, llm

    return run


def test_night_one_remembers_and_night_two_offers_them_back(run_cli, tmp_path):
    code, _ = run_cli(["a story", "--child", "Mia"], [""])  # no feedback
    assert code == 0 and ProfileStore(tmp_path / "p.json").favorites("Mia") == ["Alice", "Bob the cat"]

    night_two = BRIEF.model_copy(update={"characters": ["Bob the cat"]})  # what the model writes with Bob chosen
    _, llm = run_cli(["another story", "--child", "Mia"], ["2", ""], brief=night_two)
    assert "Bob the cat" in llm.calls[0][2] and "Alice" not in llm.calls[0][2].split("earlier stories")[-1]
    assert ProfileStore(tmp_path / "p.json").favorites("Mia")[0] == "Bob the cat"  # now seen twice


def test_the_childs_name_is_never_sent_to_the_model(run_cli):
    _, llm = run_cli(["a story", "--child", "Mia"], [""])
    run_cli(["a story", "--child", "Mia"], ["all", ""])
    assert all("Mia" not in str(call) for call in llm.calls)


def test_no_child_flag_means_nothing_is_stored(run_cli, tmp_path):
    run_cli(["a story"], [""])
    assert not (tmp_path / "p.json").exists()


def test_reframed_requests_are_not_remembered(run_cli, tmp_path):
    scary = BRIEF.model_copy(update={"needs_reframe": True, "safety_concerns": ["violence"]})
    run_cli(["a scary story", "--child", "Mia"], [""], brief=scary)
    assert not (tmp_path / "p.json").exists()


def test_forget_flag(run_cli, tmp_path, capsys):
    run_cli(["a story", "--child", "Mia"], [""])
    code, _ = run_cli(["--child", "Mia", "--forget"], [])
    assert code == 0 and "Forgot everything about Mia" in capsys.readouterr().out
    assert ProfileStore(tmp_path / "p.json").favorites("Mia") == []


def test_profiles_live_inside_the_project_by_default_and_the_env_var_can_move_them(monkeypatch, tmp_path):
    import importlib
    from pathlib import Path

    from storyteller import memory

    project = Path(memory.__file__).resolve().parent.parent
    try:
        monkeypatch.delenv("BEDTIME_STORYTELLER_HOME", raising=False)
        assert importlib.reload(memory).DEFAULT_PATH == project / ".profiles" / "profiles.json"
        monkeypatch.setenv("BEDTIME_STORYTELLER_HOME", str(tmp_path))
        assert importlib.reload(memory).DEFAULT_PATH == tmp_path / "profiles.json"
    finally:
        monkeypatch.delenv("BEDTIME_STORYTELLER_HOME", raising=False)
        importlib.reload(memory)  # leave the module as the rest of the tests expect it


def test_the_profiles_folder_is_git_ignored():
    from pathlib import Path

    root = Path(__file__).resolve().parent.parent
    assert ".profiles/" in (root / ".gitignore").read_text().splitlines()


def test_a_character_added_while_asking_for_changes_is_remembered(run_cli, tmp_path):
    run_cli(["a story", "--child", "Mia"], ["Add a dragon friend", ""], verdicts=[verdict(), verdict()], added=["a dragon"])
    assert ProfileStore(tmp_path / "p.json").favorites("Mia") == ["Alice", "Bob the cat", "a dragon"]


def test_added_characters_are_not_remembered_when_the_changed_story_fails(run_cli, tmp_path):
    failing = [verdict(safety=3, edits=["x"])] * 4
    run_cli(["a story", "--child", "Mia", "--max-revisions", "1"], ["Add a monster", ""],
            verdicts=[verdict(), *failing], added=["a monster"])
    assert ProfileStore(tmp_path / "p.json").favorites("Mia") == ["Alice", "Bob the cat"]


def test_no_child_means_the_added_character_check_is_never_made(run_cli):
    code, llm = run_cli(["a story"], ["Add a dragon friend", ""], verdicts=[verdict(), verdict()], added=["a dragon"])
    assert code == 0 and not any(call[0] == "AddedCharacters" for call in llm.calls)


def test_the_added_character_check_sees_the_request_and_known_characters_not_the_story(run_cli):
    _, llm = run_cli(["a story", "--child", "Mia"], ["Add a dragon friend", ""], verdicts=[verdict(), verdict()], added=[])
    system, user = next(c[1:3] for c in llm.calls if c[0] == "AddedCharacters")
    assert "Alice, Bob the cat" in user and "Add a dragon friend" in user and "story v" not in user
