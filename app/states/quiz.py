from aiogram.fsm.state import State, StatesGroup


class QuizStates(StatesGroup):
    waiting_for_source = State()
    source_ready = State()
    waiting_for_mode = State()
    waiting_for_count = State()
    waiting_for_custom_count = State()
    generating = State()
