"""Interactive bedtime storyteller in the terminal."""

from __future__ import annotations

import argparse
import sys
import textwrap

from .llm import ClaudeLLM, ModelRefusal
from .memory import DEFAULT_PATH, ProfileStore
from .pipeline import StoryPipeline, StoryResult
from .schemas import StoryFork

EXAMPLE_REQUEST = "A story about a girl named Alice and her best friend Bob, who happens to be a cat."


def print_text(text: str, out=print) -> None:
    out("")
    for paragraph in text.strip().split("\n"):
        out(textwrap.fill(paragraph, width=80) if paragraph.strip() else "")
    out("")


def show_story(result: StoryResult, show_judge: bool) -> None:
    # After a choice, the opening has already been read aloud, so show only what is new.
    print_text(result.unheard(result.best.story))
    if show_judge:
        print(judge_summary(result))


def judge_summary(result: StoryResult) -> str:
    lines = [f"[{result.brief.category}, ages {result.brief.age_band}]"]
    if result.brief.needs_reframe:
        lines.append(f"Reframed gently: {result.brief.story_request}")
    for draft in result.drafts:
        scores = " ".join(f"{k}={v}" for k, v in draft.verdict.scores().items())
        mark = "pass" if draft.passed else "revise"
        r = draft.readability
        lines.append(
            f"  {draft.source:<20} {mark:<6} {scores}  "
            f"[read: {r.avg_sentence_words:.0f} w/sent, {r.hard_word_share:.0%} hard{'' if r.passed else ', FAIL'}]"
        )
    lines.append(f"Showing: {result.best.source}")
    return "\n".join(lines)


def choose_path(fork: StoryFork, ask=None, out=print, mark: str | None = None) -> str:
    """Put the turning-point question to the child and return the option they pick.
    `mark` labels the option already taken, when they are choosing again."""
    ask = ask or input
    out(f"\n*** {fork.question} ***")
    for i, option in enumerate(fork.choices, start=1):
        out(f"  {i}. {option}" + ("   (the one you chose)" if option == mark else ""))
    while True:
        text = ask(f"Pick 1 to {len(fork.choices)}: ").strip()
        if text.isdigit() and 1 <= int(text) <= len(fork.choices):
            return fork.choices[int(text) - 1]
        out(f"  Please type a number from 1 to {len(fork.choices)}.")


def parse_selection(text: str, count: int) -> list[int] | None:
    """'' -> none, 'all' -> every one, '1 3' or '1,3' -> those. None means the input was not understood."""
    text = text.strip().lower()
    if not text or text in {"none", "no", "n"}:
        return []
    if text in {"all", "a", "yes", "y"}:
        return list(range(count))
    try:
        picks = sorted({int(t) - 1 for t in text.replace(",", " ").split()})
    except ValueError:
        return None
    return picks if all(0 <= i < count for i in picks) else None


def choose_favorites(child: str, favorites: list[str], ask=None, out=print) -> list[str]:
    """Offer the child's favourite characters and return the ones to bring back tonight."""
    if not favorites:
        return []
    ask = ask or input
    out(f"\nFriends {child} has met before:")
    for i, name in enumerate(favorites, start=1):
        out(f"  {i}. {name}")
    while True:
        picks = parse_selection(ask("Bring any of them back tonight? Numbers, 'all', or Enter for none: "), len(favorites))
        if picks is not None:
            return [favorites[i] for i in picks]
        out("  Please type numbers like '1 3', 'all', or press Enter.")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Bedtime stories for kids aged 5 to 10.")
    parser.add_argument("request", nargs="?", help="What the story should be about.")
    parser.add_argument("--show-judge", action="store_true", help="Print the judge's scores for each draft.")
    parser.add_argument("--max-revisions", type=int, default=2)
    parser.add_argument("--choose", action="store_true", help="Pause halfway and let the child choose what happens next.")
    parser.add_argument("--child", help="The listener's name. Turns on remembering favourite characters between nights.")
    parser.add_argument("--forget", action="store_true", help="With --child: erase what is remembered about them, then exit.")
    parser.add_argument("--profile-file", default=str(DEFAULT_PATH), help="Where favourites are kept (default: %(default)s).")
    args = parser.parse_args(argv)

    store = ProfileStore(args.profile_file)
    if args.forget:
        if not args.child:
            parser.error("--forget needs --child NAME")
        print(f"Forgot everything about {args.child}." if store.forget(args.child) else f"Nothing was remembered about {args.child}.")
        return 0

    request = args.request or input("What kind of story do you want to hear? ").strip() or EXAMPLE_REQUEST
    pipeline = StoryPipeline(ClaudeLLM(), max_revisions=args.max_revisions)
    result = None

    try:
        bring_back = choose_favorites(args.child, store.favorites(args.child)) if args.child else []
        print("\nDreaming up your story...")
        if not args.choose:
            result = pipeline.tell(request, favorites=bring_back)
        else:
            opening = pipeline.open_story(request, favorites=bring_back)
            choice = None
            if opening.fork:
                print_text(opening.text)
                choice = choose_path(opening.fork)
                print("\nWhat a good idea! Let's see what happens...")
            result = pipeline.finish_story(opening, choice)
        show_story(result, args.show_judge)

        while True:
            hint = ", 'other' to hear a different path," if result.fork else ""
            feedback = input(f"Want any changes? Type them{hint} or press Enter to say goodnight: ").strip()
            if not feedback:
                break
            if feedback.lower() == "other" and result.fork:
                other = choose_path(result.fork, mark=result.choice)
                print("\nLet's go back to the turning point and try that instead...")
                result = pipeline.take_other_path(result, other)
            else:
                print("\nTweaking the story...")
                result = pipeline.apply_feedback(result, feedback)
                if args.child:
                    pipeline.note_added_characters(result, feedback)
            show_story(result, args.show_judge)
    except ModelRefusal:
        print("I can't tell that story. How about a different adventure?")
        return 1
    except (KeyboardInterrupt, EOFError):
        print()

    if args.child and result is not None and not result.brief.needs_reframe:
        store.remember(args.child, result.brief.characters + result.added_characters)
    print("Goodnight, sleep tight!")
    return 0


if __name__ == "__main__":
    sys.exit(main())
