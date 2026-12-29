"""Help on every page, the color key, empty lists and a page that breaks: all in plain words.

`HELP` holds each page's help (keys are app.make_pages() keys): what the page answers, the two or three
things to do there, and where its data comes from. A page shows it with `title(PAGE, name)` (its one h1
with "Help" beside it), or in a toolbar row with `title_row` and `title_beside` (Home, Calendar, Program
schedules, Open needs: the day or week shown, Help beside it), or under a title it draws itself with
`ui.help_button(PAGE)`. Every page but the TV board has exactly one. The pop-over ends with the color key, so
every page explains its marks the same way.

app.py runs every page through `run_page(nav)`: if the page breaks, the person sees "This page couldn't
load. Your work is saved." with Go to Home and Try again, and the details go to the log. On a deployed copy
(the public demo, or NAC's server with sign-in on) error details aren't shown in the browser, from the first
run on (app.py calls `quiet_errors_when_deployed` right after st.set_page_config), never in a test.
"""
from __future__ import annotations

import html
import logging
import re
from dataclasses import dataclass
from datetime import date

import streamlit as st

from . import barncat
from . import config as C
from . import holds, icons, readiness, ui

_LOG = logging.getLogger(__name__)

BROKE = "This page couldn't load. Your work is saved."
CONFLICT_MARK = "⚠︎"  # ⚠ drawn as text, never as an emoji


@dataclass(frozen=True)
class Help:
    answers: str            # what the page answers
    do: tuple[str, ...]     # the two or three things to do here
    source: str             # where the data comes from
    question: str = ""      # the page's title as a question, when that reads better (the answer goes under it)


# What Roundup never changes: said here and in About the data, never under every page (Wave 23).
NEVER_CHANGES_LINE = ("Roundup never changes Outlook, Salesforce, GoMeddo, HandsOn Connect or Metabase: changes go back "
                      "as files a person checks and uploads.")

HELP: dict[str, Help] = {
    "home": Help(
        "What needs you today, and who is where. Program managers and Leadership see the day as one picture of what "
        "Showing picks: Whole center, a row per program, or one program, whose Team day has a lane per person under "
        "the Open row of what nobody covers yet (Ski & Snowboard shows its ski board, Equestrian its Day sheet). "
        "Lodge & operations opens on its rooms and vehicles, Group reservations on its groups and the volunteer team "
        "on the urgent spots to offer. Staff open on what they're on now and next; volunteers on the spots the "
        "volunteer team asks them to pick up, or on their shift that day. Ski & Snowboard staff can switch Home to "
        "Front desk: the whole day's ski board, where they check instructors and participants in.",
        ("Needs you today lists at most three things that are yours to fix, numbered as on the picture, each with its "
         "fix right there: Assign and publish puts the best fit on it, Other options picks someone else, and Decide "
         "opens a conflict with its ways to fix it. Then how many more, and Waiting for your yes: the time off, "
         "availability and drafts waiting for you, which Review opens.",
         "Pick another day with ‹ Today ›, the calendar beside the title or This week. A bar on the picture opens its "
         "booking; one too narrow for words shows its color and outline only, so point at it for its words. A name "
         "on the Team day opens that person's schedule. Open Roundup on, in the side menu under View as, picks "
         "what Roundup opens on next time in this browser: the whole center today, one program today, this week's "
         "calendar or decisions waiting. A link you open still goes where it points, and Home in the menu always opens Home.",
         "Staff: Confirm the day confirms everything you're on that day, and Can't make it sits on each booking; a "
         "booking on your time off asks nothing, as your program manager finds cover. Volunteers: your next shift "
         "comes first, with Confirm, then the spots the volunteer team offers you."),
        "The shared Outlook calendars, the program sheets and Salesforce, as of Data as of in the top bar (point at "
        "it to see the dates Roundup has loaded and where a sheet ends), plus changes made in Roundup. Changed since "
        "you looked lists Roundup's own changes since this browser last opened Home. "
        f"{NEVER_CHANGES_LINE}"),
    "find": Help(
        "A person, a group, a horse, a room, a vehicle or a day, and when each is next.",
        ("Type a name, a group, a horse, a room or vehicle, or a day.",
         "Add a day or a week to narrow it: tomorrow, Saturday or next week.",
         "Pick a result to open its details, a person's schedule or the day on Home."),
        "The shared calendars, the program sheets and Salesforce, as of the time in the header, plus changes made "
        "in Roundup. Riders, participants and notes are never searched."),
    "calendar": Help(
        "What is on, when and where, on every calendar you pick.",
        ("Pick the calendars and the view: Day, Work week, Week, Month or Agenda. The “On screen:” chips are "
         "the key and count what is shown; pick one to see only those cards. On a phone they sit under Filters.",
         "Click a booking for who is on it and what it still needs. On Day, Staff lanes shows each person's day "
         "instead; a ski group's count lists its lessons that need an instructor, each with Find someone.",
         "Program managers and Leadership fill and change a booking from its details: Find an instructor (or a "
         "room, or a horse) opens Fill this booking right there, the best picks first; click When, Where or "
         "Teaching, or Change this booking for several at once. On a computer, drag it to a new time in Day, Work "
         "week or Week. Leadership's Week opens on what needs attention; Show all shows everything."),
        "The shared Outlook calendars and Salesforce bookings, as of the time in the header, plus changes made in "
        "Roundup. A change made in Roundup is saved in Roundup only: someone changes Outlook or Salesforce too."),
    "programs": Help(
        "Each program's day and week: lessons, instructors, volunteers and horses.",
        ("Pick a program in the Program box. On a week, the chips count what needs attention and pick only those "
         "bookings, and Find someone beside a lesson with no instructor fills it right there.",
         "Click a booking for its details. On the ski Day tab, ski staff, the program manager and Leadership check "
         "people in: tap a name when they arrive, and tap again to take it back. Equestrian's Horses shows each "
         "horse's week against its limit, with Mark out and Back to work.",
         "Does it match? marks each difference between the program's sheet and Outlook, GoMeddo or Salesforce, "
         f"with its next step. Groups & holds: {holds.ORDER_HELP} Lodge has Lodge, Rooms by night, Turnovers and "
         "Vehicles."),
        "The program sheets (ski, Equestrian), the shared Outlook calendars and Salesforce. Ski & Snowboard's Audit "
        "tab lists where Salesforce and the ski sheet disagree, as of each one's last import (program managers and "
        "Leadership have it); the sheet stays the source."),
    "ski-instructor": Help(
        "Which ski lessons still need an instructor, which shifts are open to pick up, and who teaches each lesson.",
        ("Check the days that need an instructor at the top. Your own time off shows above the day, and a lesson "
         "during it is greyed out: your program manager finds cover.",
         "To pick up a shift, add your name on the lesson coverage sheet.",  # COVERAGE_STEP: linked_steps links it
         "Pick a day to see its lessons, or turn on My days to see only yours."),
        "The ski sheet and the lesson coverage sheet, as of their last import. Roundup only reads them: changes are "
        "made on the sheets."),
    "needs": Help(
        "Which lessons still need an instructor, staff, volunteers or a horse.",
        ("Pick a chip to list only that kind of need; How soon says when they fall. No instructor comes first: "
         "those lessons can't run.",
         "Assign puts the best fit on it in one pop-up; Other choices lists everyone free, each with why.",
         "Who's free opens on the next time something needs someone: Assign beside a name. On Volunteers, urgent "
         "spots come first (Approve offers one to every volunteer free then); each short spot shows its seats, "
         "filled and open, and its next step: Offer it, or Ask the volunteer team, who decide what goes out."),
        "Worked out from the schedule: what each lesson needs against who is on it."),
    "callout": Help(
        "Which shifts someone who called out leaves, and who could cover each.",
        ("Pick who called out (the people working today come first) and the days they'll miss.",
         "Mark them out: one button for every shift then, with time off if you need it. Nobody is asked why.",
         "Assign each shift's best fit, or Assign all and review them first. Undo takes back a click that was a "
         "mistake."),
        "The shared calendars and program sheets, Roundup's own plans, and the same staff rules as Open needs: "
        "no other booking then, weekly hours, days off and time off."),
    "my": Help(
        "Your shifts and lessons, today and ahead; for program managers and Leadership, anyone's week.",
        ("Answer each shift with Confirm or Can't make it, or the whole day with Confirm the day.",
         "Pick Day, Week or Two weeks beside the dates: the arrows move by that much. A link to someone's day or "
         "week opens on it.",
         "Program managers and Leadership pick a person: Confirm for them when they phone in, Mark them out and "
         "Find cover beside each booking, and see their usual week on Availability."),
        "The shared calendars and program sheets, plus shifts you were given in Roundup."),
    "my-availability": Help(
        "When you can work, so the people who plan ask you first.",
        ("Answer any request for your availability.",
         "Tick the mornings, afternoons and evenings you're free.",
         "Set your regular week once and change it any time."),
        "Only what you enter here, kept in Roundup."),
    "team": Help(
        "What waits for your yes and what a yes would leave uncovered, who can work when, and who hasn't answered.",
        ("Approve what waits: each item says what a yes leaves uncovered and suggests an answer; Approve the ones "
         "that are clear does the easy ones at once, and after Approve, Find cover opens each booking it leaves "
         "short.",
         "See Coverage by day (where only 1 or nobody is free) or by person (weekly hours, time off, levels).",
         "Ask your team for their availability under Requests and see how many have answered."),
        "Answers people give on My availability, kept in Roundup."),
    "assign": Help(
        "What is waiting to be published, what you changed, and the duties.",
        ("Drafts: Publish the ones that are clear, so they reach Home and the TV board; Review lists only the ones "
         "with a conflict.",
         "Your changes: what you changed today or this week, newest first, each with See it, and Undo where it "
         "still works.",
         "Duties: change or remove a duty, this week or next. Finding people for a booking is on Open needs."),
        "The schedule, plus plans saved in Roundup. Nothing is written to Outlook or Salesforce."),
    "prepare": Help(
        "Files to upload to HandsOn Connect, GoMeddo or Salesforce, made from Roundup's plans.",
        ("Choose a file and its dates: your team's files come first.",
         "Look over the preview and the check: leave out a day whose conflict isn't settled yet, or settle it on "
         "Conflicts.",
         "Make the file, upload it yourself and delete it. Mark each change request once Salesforce's admin "
         "answers."),
        "Roundup's own plans. A file is refused while a source is out of date or a row has a conflict; leave that "
        "day out or settle it."),
    "availability": Help(
        "When a new group or lesson could go without breaking a rule, and which days are closed.",
        ("Pick a program, all of a department's or any program, the group size and the dates.",
         "Click a time block for why it is open or not, and how many staff are free then; one marked ? By request "
         "needs a manager's OK first.",
         "Use this time: copy it for Salesforce, print it for the group, or plan a group day."),
        "The schedule with what is published in Roundup (drafts too, for a role that publishes them), the "
        "scheduling rules and the days the center is closed (holidays such as Christmas Day, and closures on the "
        "calendars). Booking only suggests times; nothing is booked or saved."),
    "sales": Help(
        "Which groups to call, where there is room to sell and whether it is staffed, and open times for groups.",
        ("Group reservations starts on Follow-ups: call the groups waiting on a step.",
         "Open spots says whether each is staffed: push the Ready ones; No instructor yet means staff it first. "
         "Last-minute picks out the next 3 days.",
         "Invite back lists past groups with nothing booked; Open times for groups finds where a new group could "
         "go."),
        "Salesforce offerings and group bookings in the latest data. Nothing here changes Salesforce."),
    "conflicts": Help(
        "Which conflicts are yours to decide, what each one is, and the best way to fix it.",
        ("Pick a kind above the list to narrow it. The line over it says how many are yours to decide and whom the "
         "rest wait on.",
         "Open a conflict to see the clash drawn and the ways to fix it: Assign and publish puts a fix in place now, "
         "Save as a draft keeps it for Assignments. Or say I'm on it, or Fine as booked with its reason: Planned "
         "this way, They share it or The data is wrong.",
         "Rules: each rule reads as a sentence. Where you may change its number, it sits in a box, and Roundup says "
         "what it would flag this week before you save; Reset to NAC's number puts it back."),
        "Roundup's checks of the schedule against NAC's scheduling rules (the Rules tab lists them). Holds are on "
        "Program schedules, Groups & Military, Holds, and Does it match? is on each program's page.",
        question="What must be fixed, and how?"),
    "staff": Help(
        "Who is over their weekly hours or short of days off, and who has hours to spare.",
        ("Read the answer line first: who is over their hours, works 6 days in a row or has no usual week on file.",
         "Each row has an hours bar against the person's limit (over it, a clock and Over hours) and Their week, "
         "which opens Someone's schedule.",
         "Program managers and Leadership choose what staff see on their Home: two switches per program, each "
         "saved at once."),
        "Time on the shared calendars, plus setup and takedown. Not timesheets or payroll.",
        question="Who is over their hours?"),
    "resources": Help(
        "What to fix first among vehicles, rooms and lodge rooms, whether one is free, and the day by hour.",
        ("Fix what is double-booked or in a closed room: Find another vehicle or room.",
         "Ask Is it free? for a time: one sentence answers it.",
         "See the day by hour: grey is in use, dashed is double-booked, hatched is closed."),
        "Bookings on the shared Outlook calendars and in Salesforce, plus changes made in Roundup."),
    "health": Help(
        "How fresh each source is, and what Roundup can and can't see.",
        ("Check each source's time.",
         "If one is out of date, ask for the data to be refreshed."),
        "Roundup's own record of each refresh."),
}


# ---------------------------------------------------------------------------
# The color key: every mark is an icon and a word, never color alone
# ---------------------------------------------------------------------------
def key_items() -> list[tuple[str, str, str, str]]:
    """(CSS class, icon, word, what it means) for each mark the schedules use."""
    w, i = readiness.WORDS, readiness.ICONS
    hold, draft = C.STATUSES["hold"], C.STATUSES["draft"]
    return [  # worst first, as the pictures rank them
        (f"rb-st rb-st-{readiness.NO_INSTRUCTOR}", i[readiness.NO_INSTRUCTOR], w[readiness.NO_INSTRUCTOR],
         "Nobody to teach it yet. Fix these first."),
        (f"rb-st rb-st-{readiness.NEEDS}", i[readiness.NEEDS], w[readiness.NEEDS],
         "Still short of volunteers, staff or a horse."),
        ("rb-st rb-st-conflict", CONFLICT_MARK, "Conflict", "Breaks a scheduling rule. Conflicts says how to fix it."),
        (f"rb-st rb-st-{readiness.UNKNOWN}", i[readiness.UNKNOWN], w[readiness.UNKNOWN],
         "The schedule doesn't say who is on it yet."),
        (f"rb-st rb-st-{readiness.READY}", i[readiness.READY], w[readiness.READY],
         "An instructor is on it and nothing is missing."),
        ("rb-status rb-status-hold", hold["icon"], hold["label"], "Pencilled in, not confirmed yet."),
        ("rb-status rb-status-draft", draft["icon"], draft["label"],
         "A plan in Roundup that isn't published yet. Only the people who plan see it."),
    ]


def color_key_html() -> str:
    rows = "".join(
        f"<li style='margin:.3rem 0'><span class='{cls}'><span aria-hidden='true'>{html.escape(mark)}</span> "
        f"{html.escape(word)}</span> {html.escape(meaning)}</li>" for cls, mark, word, meaning in key_items())
    return (f"<ul aria-label='What the colors and marks mean' style='list-style:none;padding:0;margin:.2rem 0'>"
            f"{rows}</ul>")


def color_key() -> None:
    st.markdown(color_key_html(), unsafe_allow_html=True)


# ---------------------------------------------------------------------------
# Help beside the title
# ---------------------------------------------------------------------------
COVERAGE_STEP = "To pick up a shift, add your name on the lesson coverage sheet."


def linked_steps(do: tuple[str, ...]) -> tuple[str, ...]:
    """Things to do as Help says them (Markdown): where a step names the lesson coverage sheet (COVERAGE_STEP), the
    sheet's link when Roundup has one (C.SHEET_LINKS['ski_coverage'], set on the machine that runs it), else who to
    ask for it. Every other step stays as written."""
    url = str(C.SHEET_LINKS.get("ski_coverage") or "").strip()
    sheet = (f"To pick up a shift, add your name on [the lesson coverage sheet]({url})." if url else
             "To pick up a shift, add your name on the lesson coverage sheet: ask your program manager for the link.")
    return tuple(sheet if s == COVERAGE_STEP else s for s in do)


def panel(page: str) -> None:
    """What the Help pop-over holds: the page's three lines, then the color key."""
    h = HELP.get(page)
    if h is not None:
        st.markdown(f"**{h.answers}**")
        st.markdown("What to do here:\n" + "\n".join(f"- {step}" for step in linked_steps(h.do)))
        st.caption(f"Where it comes from: {h.source}")
    st.markdown("**What the marks mean**")
    color_key()


def button(page: str) -> None:
    """A "Help" pop-over (the word is on it, so it needs no spoken name)."""
    with st.popover("Help", icon=":material/help:", key=f"rb_help_{page}"):
        panel(page)


def title(page: str, name: str, question: str = "", shown: str = "") -> None:
    """The page's one h1 with Help beside it. A question as the title ("Is it free?") keeps the page's name
    in front for screen readers, so their list of headings still says which page this is; so do other words
    shown in place of the name (`shown`, such as "Pat Example's schedule"; ui.page_title). The row never wraps:
    a long title wraps onto a second line beside Help, so Help never drops under it on a phone. The h1 is as
    wide as its words, so Help sits right after them on every page, as in the toolbars (title_beside)."""
    question = question or ("" if shown and shown != name else (HELP[page].question if page in HELP else ""))
    with st.container(horizontal=True, wrap=False, vertical_alignment="center", gap="small",
                      key=f"rb_title_{page}"):
        if question:
            st.markdown(question_h1(name, question), unsafe_allow_html=True, anchors=False)
        elif shown and shown != name:
            st.markdown(ui.page_title(name, title_words(shown)), unsafe_allow_html=True, anchors=False)
        else:
            st.markdown(f"<h1>{_words(name)}</h1>", unsafe_allow_html=True, anchors=False)
        button(page)


def title_beside(page: str, name: str, shown: str, extra: str = "") -> None:
    """A day's or week's title in a page's toolbar row (Home, Calendar, Program schedules, Open needs), with
    Help beside it. Call it inside the row's title container (`<x>_title`, made with title_row)."""
    st.markdown(ui.page_title(name, title_words(shown)) + extra, unsafe_allow_html=True, anchors=False)
    button(page)


# Where a title beside Help may not wrap (no-break spaces; ui.inject_css also balances a title's lines): never a
# line that starts with "·" or "–", never a year alone on a line ("19, 2026"), never a first name apart from its
# initial ("Sam R.'s schedule"), and never a month apart from its day (cp3a #4: "December 28, 2026 – January" /
# "1, 2027"). A whole date with its year, "September 30, 2026", still fits a phone's title line at extra-large text.
# Only a week inside one month may part after its month ("December" / "19–25, 2026"): whole, it is wider than that
# line, and it would break inside a word instead.
_TITLE_JOINS = tuple((re.compile(p), r) for p, r in (
    (r" (?=[·–](?: |$))", "\u00a0"),                            # the word before a "·" or "–"
    (r"(?<=\d), (?=\d{4}\b)", ",\u00a0"),                        # a day and its year
    (r"\b([A-Z][a-z]+) (?=[A-Z]\.(?![A-Za-z]))", "\\1\u00a0"),   # a first name and its initial
    (r"\b(January|February|March|April|May|June|July|August|September|October|November|December) "
     r"(?=\d{1,2}(?![\d\u2060–]))", "\\1\u00a0"),                 # a month and its day, never a week's "19–25"
))


def title_words(text: str) -> str:
    """A title's words with the spaces it may never wrap at made no-break (_TITLE_JOINS)."""
    for pattern, joined in _TITLE_JOINS:
        text = pattern.sub(joined, text)
    return text


def title_row(key: str, gap: str = "small"):
    """The title's container in a page's toolbar row: the title and Help side by side, never wrapping (on a
    phone the title takes its own line above the toolbar's buttons and wraps there, beside Help). `gap`: Home's is
    "xsmall" on a phone, where its line holds two buttons beside the title."""
    return st.container(key=key, width="stretch", horizontal=True, wrap=False, vertical_alignment="center",
                        gap=gap)


def _words(text: str) -> str:
    """Roundup's own words as HTML: a plain "&" stays as it is ("Staff & hours")."""
    return html.escape(text, quote=False).replace("&amp;", "&")


def question_h1(name: str, question: str) -> str:
    """<h1>: the page's name for screen readers (hidden on screen), then the question. Page names are
    Roundup's own words, so a plain "&" stays as it is ("Staff & hours")."""
    return f"<h1><span class='rb-sr'>{_words(name)}: </span>{html.escape(question, quote=False)}</h1>"


def answer(text: str, ok: bool) -> str:
    """The answer under a question title, as HTML: an icon and words (never color alone)."""
    mark = icons.icon("ok" if ok else "warning")
    return f"<p style='font-size:1.05rem;font-weight:600;margin:-.2rem 0 .7rem'>{mark}{html.escape(text)}</p>"


# ---------------------------------------------------------------------------
# Empty lists: what is empty, for which dates, and what to do (the page adds the button)
# ---------------------------------------------------------------------------
def dates(first: date, last: date) -> str:
    """'Dec 17' or 'Dec 17 to Dec 23'."""
    a, b = f"{first:%b} {first.day}", f"{last:%b} {last.day}"
    return a if first == last else f"{a} to {b}"


# The four kinds of empty (Wave 22), each with what to do when the page gives no words of its own: nothing yet,
# nothing on these dates, nothing matches the filters, and a source Roundup couldn't read.
YET, DATES, FILTERS, SOURCE = "yet", "dates", "filters", "source"
EMPTY_TODO = {YET: "This fills in on its own once there is something to show.",
              DATES: "Pick other dates.",
              FILTERS: "Clear the filters to see everything.",
              SOURCE: "Roundup couldn't read it this time. Ask the Roundup administrator: About the data says when "
                      "each source was last read."}


def empty_words(kind: str, todo: str = "") -> str:
    """What to do under an empty list: the page's own words, else its kind's (EMPTY_TODO)."""
    return todo or EMPTY_TODO.get(kind, "")


def empty(what: str, todo: str = "", cat: str = "", kind: str = "") -> None:
    """An empty list in words: what is empty (for which dates), then what to do, the page's own words or its kind's
    (EMPTY_TODO: YET, DATES, FILTERS or SOURCE; a source Roundup couldn't read has the warning mark). `cat` names a
    barn cat spot (barncat.SPOTS) whose cat sits under the words."""
    todo = empty_words(kind, todo)
    body = f"<strong>{html.escape(what)}</strong>" + (f"<br>{html.escape(todo)}" if todo else "")
    mark = icons.icon("warning" if kind == SOURCE else "info")
    tag = f" data-kind='{html.escape(kind, quote=True)}'" if kind in EMPTY_TODO else ""
    st.markdown(f"<div class='rb-empty-state' role='note'{tag}>{mark}{body}{barncat.spot(cat)}</div>",
                unsafe_allow_html=True)


# ---------------------------------------------------------------------------
# A page that breaks
# ---------------------------------------------------------------------------
def _details_shown() -> bool:
    return str(st.get_option("client.showErrorDetails")).lower() in ("full", "true")


def _in_app_test() -> bool:
    """Run by Streamlit's AppTest (tests). AppTest patches streamlit.config.get_option, which st.get_option
    doesn't see, so this asks the config module itself."""
    from streamlit import config as st_config
    try:
        return bool(st_config.get_option("global.appTest"))
    except Exception:  # noqa: BLE001 - an unknown option means a real server
        return False


def deployed() -> bool:
    """A copy other people use: the public demo (Streamlit Community Cloud) or NAC's server (sign-in on)."""
    from . import auth
    from .salesforce import settings as host  # only to ask where Roundup is running: it reads nothing
    return host.on_streamlit_cloud() or auth.auth_mode() == auth.AZURE


def quiet_errors_when_deployed() -> None:
    """On a deployed copy an error shows a plain message, never its details: those go to the app's log
    (Streamlit Community Cloud: Manage app). Locally and in tests the details stay on, for whoever fixes it.
    Done here rather than in .streamlit/config.toml, which would hide them locally and in tests too. Never in
    a test: the option is the whole process's, so it would leak into every test after it (broke() still hides
    the details there, as it decides for each error)."""
    if deployed() and _details_shown() and not _in_app_test():
        st.set_option("client.showErrorDetails", "none")


def broke(ex: BaseException, here: str = "") -> None:
    """What a person sees instead of a page that broke."""
    st.markdown(f"<div class='rb-banner rb-banner-warn' role='note'>{icons.icon('warning')}<strong>{BROKE}"
                "</strong> Something went wrong on Roundup's side, and it has been noted.</div>",
                unsafe_allow_html=True)
    home = ui.PAGES.get("home")
    with st.container(horizontal=True, gap="small", key="rb_broke"):
        if home is not None and here != getattr(home, "url_path", ""):
            st.page_link(home, label="Go to Home", icon=":material/home:")
        st.button("Try again", icon=":material/refresh:", key="rb_try_again",
                  help="Load this page again. Nothing you saved is lost.")
    barncat.draw("broke")
    if _details_shown() and not deployed():
        with st.expander("Details for whoever looks after Roundup"):
            st.exception(ex)


def run_page(nav) -> None:
    """Run the page picked in the menu (app.py: in place of nav.run()). st.rerun, st.stop and st.switch_page
    aren't Exceptions, so they still work; anything else shows `broke` and is logged."""
    quiet_errors_when_deployed()
    here = getattr(nav, "url_path", "") or ""
    try:
        nav.run()
    except Exception as ex:  # noqa: BLE001 - every page failure gets the same plain message
        _LOG.exception("The %s page couldn't load", here or "home")
        broke(ex, here)
