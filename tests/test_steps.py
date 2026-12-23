"""Checks the exact calculations: the AI writes the steps, and Python calculates them. No AI is needed here.

    .venv\\Scripts\\python.exe -m unittest discover tests
"""
import sys
import unittest
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from lumen import steps  # noqa: E402

NOW = datetime(2026, 12, 22, 9, 5)


def work(question, *lines):
    """Each line is (what, unit, calculation) or (what, fact)."""
    written = [dict(zip(("what", "fact"), line)) if len(line) == 2 else dict(zip(("what", "unit", "calculate"), line)) for line in lines]
    return steps.work_out(written, question, NOW)


class Calculations(unittest.TestCase):
    def shown(self, question, *lines):
        worked, problem = work(question, *lines)
        self.assertEqual(problem, "", question)
        return worked.shown.splitlines()

    def result(self, question, unit, text, what="result"):
        return self.shown(question, (what, unit, text))[-1].split(" = ")[-1].removeprefix("- Result: ")

    def refused(self, question, *lines):
        worked, problem = work(question, *lines)
        self.assertIsNone(worked, lines)
        return problem

    def test_steps_use_earlier_results(self):
        self.assertEqual(self.shown("A shirt costs RM80. It has a 25% discount, and then 6% tax is added.",
                                    ("price after the discount", "RM", "80 * (1 - 25/100)"), ("tax", "RM", "(step1) * 6/100"), ("total", "RM", "step1 + step2")),
                         ["- Price after the discount: 80 × (1 − 25 ÷ 100) = RM60", "- Tax: 60 × 6 ÷ 100 = RM3.60", "- Total: 60 + 3.6 = RM63.60"])
        self.assertEqual(self.shown("My essay is 1,340 words, the limit is 1,000 and I cut 15%",
                                    ("new length", "words", "1,340 × (1 − 15/100)"), ("is it short enough", "", "step1 <= 1000")),
                         ["- New length: 1,340 × (1 − 15 ÷ 100) = 1,139 words", "- Is it short enough? No, because 1,139 is more than 1,000"])

    def test_comparisons(self):
        for text, answer in (("step1 >= 5", "Yes, because 5 is the same as 5"), ("step1 > 8", "No, because 5 is less than 8"), ("step1 < 8", "Yes, because 5 is less than 8")):
            self.assertEqual(self.shown("2, 3, 5 and 8", ("sum", "", "2 + 3"), ("enough?", "", text))[1], f"- Enough? {answer}")
        self.assertEqual(self.shown("one costs 3 and the other one 4", ("which one is cheaper", "", "3 < 4")), ["- Which one is cheaper? 3 is less than 4"])
        self.assertEqual(self.shown("the movie is 2 hours 28 minutes long and starts at 9:15 pm", ("end", "", "21:15 + 2:28"), ("is it before midnight", "", "step1 < 24:00")),
                         ["- End: 21:15 + 2 hours 28 minutes = 23:43", "- Is it before midnight? Yes, because 23:43 is before 24:00"])
        self.assertEqual(self.shown("i have 2 hours, and one of 5 tasks takes 20 minutes", ("time for the tasks", "minutes", "5 * 20"), ("enough", "", "step1 <= 2:00")),
                         ["- Time for the tasks: 5 × 20 minutes = 100 minutes (1 hour 40 minutes)", "- Enough? Yes, because 100 minutes is less than 2 hours"])

    def test_brackets_stay_where_they_are_needed(self):
        for text, written in (("8 - (5 - 2)", "8 − (5 − 2) = 5"), ("8 / (4 * 2)", "8 ÷ (4 × 2) = 1"), ("(8 + 4) / 2", "(8 + 4) ÷ 2 = 6"), ("8 + (5 + 2)", "8 + 5 + 2 = 15"),
                              ("(8 * 4) / 2", "8 × 4 ÷ 2 = 16"), ("-(5) + 8", "−5 + 8 = 3"), ("2 - 8", "2 − 8 = −6")):
            self.assertEqual(self.shown("2, 4, 5 and 8", ("x", "", text)), [f"- X: {written}"])

    def test_times_of_day_and_lengths(self):
        self.assertEqual(self.shown("i sleep at 11:45 pm and wake up at 6:20 am", ("length of the sleep", "hours", "6:20 + 24:00 - 23:45")),
                         ["- Length of the sleep: 6:20 + 24:00 − 23:45 = 6 hours 35 minutes"])
        self.assertEqual(self.shown("my flight leaves at 14:30, i must be there 3 hours before and the trip takes 1 hour 15 minutes",
                                    ("arrive at the airport", "", "14:30 - 3:00"), ("leave home", "", "step1 - 1:15")),
                         ["- Arrive at the airport: 14:30 − 3 hours = 11:30", "- Leave home: 11:30 − 1 hour 15 minutes = 10:15"])
        self.assertEqual(self.shown("my class starts at 8 am and has 6 lessons of 40 minutes with 2 breaks of 15 minutes",
                                    ("lessons and breaks", "minutes", "6 * 40 + 2 * 15"), ("end", "", "8:00 + step1")),
                         ["- Lessons and breaks: 6 × 40 minutes + 2 × 15 minutes = 270 minutes (4 hours 30 minutes)", "- End: 8:00 + 270 minutes = 12:30"])
        self.assertEqual(self.result("i go to bed at 23:00 and sleep 8 hours", "", "23:00 + 8:00"), "7:00 on the next day")
        self.assertEqual(self.result("i start at 1:00 and need 2 hours before", "", "1:00 - 2:00"), "23:00 on the day before")
        self.assertEqual(self.result("i studied from 2:20 pm to 5:05 pm", "hours", "17:05 + 24:00 - 14:20"), "2 hours 45 minutes")        # not 26 hours
        self.assertEqual(self.result("24 hours and 3 hours", "hours", "24:00 + 3:00"), "27 hours")
        self.assertEqual(self.result("我下午3点开始看书，看了2个半小时，几点结束？", "", "15:00 + 2:30"), "17:30")
        self.assertEqual(self.result("i start at half past 5 and work 2 and a half hours", "", "17:30 + 2:30"), "20:00")
        self.assertEqual(self.result("the film starts at noon and takes 2h45", "", "12:00 + 2:45"), "14:45")
        self.assertEqual(self.result("i have an hour and need 20 minutes for lunch", "minutes", "1:00 - 0:20"), "40 minutes")
        self.assertEqual(self.result("school starts at 7:40 and it takes 10 minutes", "", "7:40 - 10 minutes"), "7:30")
        self.assertEqual(self.result("school starts at 7:40 and it takes 10 minutes", "", "7:40 - 10:00"), "7:30")
        self.assertEqual(self.result("the trip takes 1 hour 5 minutes and starts at 2:30 pm", "", "14:30 + 1 hour 5 minutes"), "15:35")
        self.assertEqual(self.shown("i have classes from 8:30 am to 3:15 pm with a 1 hour lunch", ("all", "minutes", "15:15 - 8:30"), ("classes", "minutes", "step1 - 1")),
                         ["- All: 15:15 − 8:30 = 405 minutes (6 hours 45 minutes)", "- Classes: 405 minutes − 1 hour = 345 minutes (5 hours 45 minutes)"])
        self.assertEqual(self.result("the bus leaves at 8:10 and needs an hour", "", "8:10 + 1"), "9:10")
        self.assertEqual(self.result("a book costs 80 and i have 1 hour. it is 25% off", "", "80 * (1 - 25/100)"), "60")
        self.assertEqual(self.result("school starts at 7:40 and it takes 10 minutes", "", "19:40 - 0:10"), "7:30")
        for text in ("4:30 + 24:00 - 20:00", "4:30 + 24:00 - 8:00", "16:30 + 24:00 - 20:00"):          # the AI mixes up am and pm
            self.assertEqual(self.result("my shift is from 8 pm to 4:30 am", "hours", text), "8 hours 30 minutes", text)
        self.assertEqual(self.result("i work from 4:30 pm to 8 pm", "hours", "8:00 + 24:00 - 16:30"), "3 hours 30 minutes")
        self.assertEqual(self.result("my flight leaves at 14:30 and i must be there 3 hours before", "", "14:30 - 0:3"), "11:30")
        self.assertEqual(self.result("my bus leaves at 14:30 and i must be there 5 minutes before", "", "14:30 - 0:5"), "14:25")
        self.assertEqual(self.result("My lesson finishes at 4:15 pm and lasts 75 minutes. When did it start?", "", "16:15 - 0:75"), "15:00")
        self.assertEqual(self.result("dinner starts at 7:40 and it takes 10 minutes", "", "19:40 - 0:10"), "19:30")
        self.assertEqual(self.result("i work from 9:00 to 5:30", "hours", "17:30 - 9:00"), "8 hours 30 minutes")
        self.assertEqual(self.result("my class is at 7:40. how much time do i have", "minutes", "19:40 - now"), "635 minutes (10 hours 35 minutes)")
        self.assertEqual(self.result("It is 22:30 now and my train leaves at 7:05 am", "hours", "7:05 + 24:00 - now"), "8 hours 35 minutes")
        self.assertEqual(self.result("It's 3 pm now. when is it 2 hours later", "", "now + 2:00"), "17:00")
        self.assertEqual(self.result("现在下午3点，2小时后是几点？", "", "now + 2:00"), "17:00")
        self.assertEqual(self.result("i study 2 hours from now", "", "now + 2:00"), "11:05")
        self.assertEqual(self.result("my class starts at 5 pm and ends at 7 pm. how long until it starts?", "minutes", "17:00 - now"), "475 minutes (7 hours 55 minutes)")
        self.assertEqual(self.result("the bus leaves at 9.30 and i need 40 minutes", "", "9:30 - 0:40"), "8:50")
        self.assertEqual(self.result("i wake up at 8 and need 1 hour", "", "8:00 - 1:00"), "7:00")
        self.assertEqual(self.result("早上8点上课，上3个小时，什么时候下课", "", "8:00 + 3:00"), "11:00")

    def test_every_number_has_its_unit(self):
        study = "i studied from 2:20 pm to 5:05 pm with a 20 minute break"
        self.assertEqual(self.shown(study, ("whole time", "minutes", "17:05 - 14:20"), ("study time", "minutes", "step1 - 20")),
                         ["- Whole time: 17:05 − 14:20 = 165 minutes (2 hours 45 minutes)", "- Study time: 165 minutes − 20 minutes = 145 minutes (2 hours 25 minutes)"])
        self.assertEqual(self.shown(study, ("whole time", "hours", "17:05 - 14:20"), ("study time", "hours", "step1 - 20"))[1],
                         "- Study time: 2 hours 45 minutes − 20 minutes = 2 hours 25 minutes")
        self.assertEqual(self.result(study, "", "17:05 - 14:20 - 0:20"), "145 minutes (2 hours 25 minutes)")
        for question, unit, text, result in (
                ("i start at 8:00 and work 90 minutes", "", "8:00 + 90", "9:30"),
                ("one lesson is 40 minutes, i have 6", "hours", "0:40 * 6", "4 hours"),
                ("one lesson is 40 minutes, i have 6", "hours", "6 * 40", "4 hours"),                        # the AI forgot to divide by 60
                ("one lesson is 40 minutes, i have 6", "hours", "6 * 40 / 60", "4 hours"),
                ("one lesson is 40 minutes, i have 6", "minutes", "6 * 40", "240 minutes (4 hours)"),
                ("how many 20 minute lessons fit into 3 hours", "lessons", "3 / 20", "9 lessons"),
                ("i study 3 hours a day for 5 days", "hours", "3 * 5", "15 hours"),
                ("i study 3 hours a day for 5 days", "minutes", "3 * 5", "900 minutes (15 hours)"),
                ("i study 3 hours a day for 5 days and 40 minutes on sunday", "hours", "3 * 5 + 0:40", "15 hours 40 minutes"),
                ("i study 40 minutes every day for a week", "minutes", "40 * 7", "280 minutes (4 hours 40 minutes)"),
                ("seven people share 21 days of work", "days", "21 / 7", "3 days"),
                ("i work 8 hours for 12 ringgit", "RM", "12 * 8", "RM96"),
                ("1.5 litres cost RM4.50", "RM per litre", "4.50 / 1.5", "RM3 per litre"),
                ("1.5 litres cost RM4.50", "dollars/litre", "4.50 / 1.5", "RM3/litre"),
                ("a 500 g pack costs 3.20", "dollars per kg", "3.20 / 0.5", "6.4 per kg"),                    # nobody said that these are dollars
                ("a book with 420 pages in 2 weeks", "pages", "420 / 14", "30 pages"),                       # 14 days are 2 weeks
                ("i sleep 1.5 hours", "minutes", "90", "90 minutes (1 hour 30 minutes)"),
                ("看了2个半小时", "hours", "2.5", "2 hours 30 minutes"),
                ("8 hours with a 10 minute break in every hour", "minutes", "8 * 10", "80 minutes")):
            self.assertEqual(self.result(question, unit, text), result, (question, text))
        class_time = "my class starts at 8 am and takes 270 minutes"
        self.assertEqual(self.shown(class_time, ("length", "minutes", "270"), ("end", "", "8:00 + step1 / 60")), ["- End: 8:00 + 270 minutes ÷ 60 = 12:30"])

    def test_dates(self):
        self.assertEqual(self.shown("my exam is on 14 february 2027", ("time left", "days", "2027-02-14 - today")),
                         ["- Time left: 14 February 2027 − 22 December 2026 = 54 days (7 weeks and 5 days)"])
        self.assertEqual(self.shown("how many weeks until 14 february 2027", ("days left", "days", "2027-02-14 - today"), ("weeks left", "", "step1 / 7"))[1],
                         "- Weeks left: 54 ÷ 7 = 7 weeks and 5 days")
        for question, unit, text, result in (
                ("how many weeks until 14 february 2027", "weeks", "2027-02-14 - today", "7 weeks and 5 days"),
                ("how many months until 14 february 2027", "months", "2027-02-14 - today", "1 month and 23 days (54 days)"),        # months are not equally long
                ("I have been learning English since 1 September 2024. How many months is that?", "months", "today - 2024-09-01", "27 months and 21 days (842 days)"),
                ("how many months are there from 1 march 2027 to 1 june 2027", "months", "2027-06-01 - 2027-03-01", "3 months (92 days)"),
                ("how many weeks are 21 days", "weeks", "21 / 7", "3 weeks"),
                ("what day is it in 100 days", "", "today + 100", "Thursday, 1 April 2027"),
                ("what day is it in 3 weeks", "", "today + 3", "Tuesday, 12 January 2027"),
                ("what day is it in 2 months", "", "today + 2", "Monday, 22 February 2027"),
                ("which day was 10 months before 31 december 2026", "", "2026-12-31 - 10", "Saturday, 28 February 2026"),
                ("i was born on 5 may 2009. how old am i", "years", "today - 2009-05-05", "17 years and 7 months"),
                ("i was born on 5 may 2009. how old am i in days", "days", "today - 2009-05-05", "6,440 days"),
                ("how many words in 3 months with 10 words a day", "words", "3 * 30 * 10", "900 words"),
                ("i was born on 5 may 2009. how old am i one day later", "years", "today + 2/2 - 2009-05-05", "17 years and 7 months"),
                ("i was born on 22 december 2009. how old am i", "years", "today - 2009-12-22", "17 years"),
                ("i was born on 23 december 2009. how old am i", "years", "today - 2009-12-23", "16 years and 11 months")):
            self.assertEqual(self.result(question, unit, text), result, (question, text))

    def test_results_in_words_that_help(self):
        self.assertEqual(self.shown("my phone costs 1899 and i save 150 every month", ("time needed", "months", "1899 / 150")),
                         ["- Time needed: 1,899 ÷ 150 = 12.66 months (12 is not enough, so 13)"])
        self.assertEqual(self.shown("3 friends pay RM139.26 together", ("cost per person", "RM", "139.26 / 3")), ["- Cost per person: 139.26 ÷ 3 = RM46.42"])
        self.assertEqual(self.shown("3 friends pay 139.26 together", ("cost for each person", "", "139.26 / 3")), ["- Cost for each person: 139.26 ÷ 3 = 46.42"])
        self.assertEqual(self.shown("i read 12 pages in 20 minutes, how long for 300", ("speed", "pages per minute", "12 / 20"), ("time", "minutes", "300 / step1")),
                         ["- Speed: 12 ÷ 20 minutes = 0.6 pages per minute", "- Time: 300 ÷ 0.6 = 500 minutes (8 hours 20 minutes)"])
        self.assertEqual(self.shown("a bus has 45 seats and we are 10,000,000", ("buses", "", "10,000,000 / 45")),
                         ["- Buses: 10,000,000 ÷ 45 = 222,222.2222 (222,222 is not enough, so 222,223)"])
        self.assertEqual(self.result("a coat for RM90 at half price", "RM", "90 * 0.5"), "RM45")

    def test_puzzles_without_calculation(self):
        worked, _ = work("Dan, Anna, Ben and Cara: who is the second oldest", ("order from oldest to youngest", "Dan, Anna, Ben, Cara"))
        self.assertEqual(worked.results, "1. order from oldest to youngest: first = Dan, second = Anna, third = Ben, fourth and last = Cara")
        self.assertEqual((worked.shown, worked.last), ("- Order from oldest to youngest: Dan, Anna, Ben, Cara", "Order from oldest to youngest: Dan, Anna, Ben, Cara"))
        self.assertIn("second and in the middle = Leo", work("Mia, Leo and Sam", ("from left to right", "Mia, Leo, Sam"))[0].results)

    def test_money_is_written_like_in_the_question(self):
        for question, unit, shown in (("one egg costs 55 cents. can i buy 24 eggs with RM15?", "dollars", "RM13.20"), ("55 cents for 1 of 24 eggs, i have 15 rm", "$", "RM13.20"),
                                      ("one of 24 eggs costs 55 cents", "$", "$13.20"), ("24 eggs for 0.55 euros each", "euros", "13.20 euros"),
                                      ("24 eggs for 0.55 each", "dollars", "13.2"),
                                      ("24 eggs for 0.55 euros each, how many ringgit if 1 euro is 1 ringgit", "RM", "RM13.20")):
            self.assertEqual(self.shown(question, ("eggs", unit, "24 * 0.55")), [f"- Eggs: 24 × 0.55 = {shown}"])

    def test_a_step_without_a_calculation_is_not_shown(self):
        worked, _ = work("one egg costs 55 cents", ("price of an egg", "$", "0.55"), ("2 dozen eggs", "$", "2 * 12 * step1"))
        self.assertEqual(worked.results.splitlines()[0], "1. price of an egg: $0.55")
        self.assertEqual((worked.shown, worked.last), ("- 2 dozen eggs: 2 × 12 × 0.55 = $13.20", "2 dozen eggs: $13.20"))

    def test_wrong_steps_are_refused(self):
        for question, line, reason in (
                ("i read 12 pages in 20 minutes, how long for 300 pages", ("time", "minutes", "300 * 1.75"), "1.75 is not in the question"),        # calculated by the AI
                ("i start at 8:00 and read 90 pages", ("end", "", "8:00 + 90"), "a time and a number do not fit together"),
                ("i start at 8:00 and work 90 minutes", ("end", "", "9:37"), "9:37 is not in the question"),
                ("i finish at 6:45 pm and the shop closes at 9 pm", ("time", "minutes", "21:45 - 18:45"), "21:45 is not in the question. Use the times there (18:45, 21:00) or"),
                ("i finish at 6:45 pm and the shop closes at 9 pm", ("time", "minutes", "21:00 - 7:45"), "7:45 is not in the question"),
                ("i sleep at 11:45 pm and wake up at 6:20 am", ("sleep", "hours", "6:20 - 23:45"), "add 24:00 to the morning"),
                ("my exam is on 14 february 2027", ("time left", "days", "today - 2027-02-14"), "Write the later date first"),
                ("i start at 8 am and drive 2 hours", ("arrive", "minutes", "8:00 + 2:00"), "the result is a time of day, and not a number of minutes"),
                ("i study 3 hours a day for 5 days", ("sum", "hours", "3 + 5"), "these two units do not fit together"),
                ("i was born on 5 may 2009", ("birthday", "", ""), "Step 1 (birthday) is empty"),
                ("30 february 2027", ("date", "", "2027-02-30"), "can not be calculated"),
                ("share 10 by 0", ("each", "", "10 / 0"), "divides by zero"),
                ("add 2 and 3", ("sum", "", "2 plus 3"), "not a simple calculation"),
                ("add 2 and 3", ("sum", "", "2 ** 3"), "not a simple calculation"),
                ("add 2 and 3", ("sum", "", "__import__('os')"), "not a simple calculation"),
                ("add 2 and 3", ("sum", "", "2 < 3 < 5"), "can not be compared"),
                ("add 2 and 3", ("sum", "", "step4 + 2"), "step4 has no result"),
                ("add 2 and 3", ("sum", "", "today * 2"), "do not fit together"),
                ("add 2 and 3", ("sum", "it is 6"), "there is no calculation")):
            self.assertIn(reason, self.refused(question, line))
        self.assertIn("is empty", self.refused("Anna is older than Ben", ("oldest", "")))
        self.assertIn("only repeat", self.refused("i start at 3 pm and read for 2 hours. when do i stop", ("start", "", "15:00"), ("reading", "hours", "2:00")))
        self.assertIn("not about the time now. Use the times there (6:20, 23:45) or", self.refused("i sleep at 11:45 pm and wake up at 6:20 am", ("sleep", "hours", "6:20 + 24:00 - now")))
        sleep = "It is 22:30 now and my train leaves at 7:05 am. I need 1 hour in the morning. How long can I sleep?"
        self.assertIn("asks for a length of time, but the last step gives a time of day (6:05)", self.refused(sleep, ("wake up", "", "7:05 - 1:00")))
        self.assertIn("asks for a time, but the last step gives a length (55 minutes)", self.refused("the cake needs 15 minutes and then 40 minutes. when do i start?", ("all", "minutes", "0:15 + 0:40")))
        self.assertEqual(self.result(sleep, "hours", "7:05 + 24:00 - 1:00 - now"), "7 hours 35 minutes")
        self.assertEqual(self.result("i save 250 a month and need 1500. when can i buy it?", "months", "1500 / 250"), "6 months")
        days = "How many days are there between 3 March 2027 and 20 April 2027?"
        self.assertIn("Write the dates themselves", self.refused(days, ("march", "days", "31 - 3"), ("all", "days", "step1 + 20")))
        self.assertEqual(self.result(days, "days", "2027-04-20 - 2027-03-03"), "48 days (6 weeks and 6 days)")
        self.assertIn("Write the dates themselves", self.refused("3月3日到4月20日有多少天？", ("all", "days", "31 - 3 + 20")))
        self.assertEqual(self.result("the sale is from 3 march to 20 april. a bag costs RM80 with 25% off", "RM", "80 * (1 - 25/100)"), "RM60")
        self.assertIn("not equally long", self.refused("i was born on 5 may 2009. how old am i in days", ("age", "years", "today - 2009-05-05"), ("days", "days", "step1 * 365")))
        self.assertIn("there is no calculation", self.refused("add 2 and 3"))
        # step 1 is the end and not the whole time, so the AI hears which step it needs
        self.assertIn("The length is in step2", self.refused("i studied from 2:20 pm to 5:05 pm with a 20 minute break", ("end", "", "17:05"),
                                                             ("whole time", "minutes", "17:05 - 14:20"), ("study time", "minutes", "step1 - 20")))
        awake = "I woke up at 6:20 am and it is 10:20 pm now. How long have I been awake?"
        self.assertIn("already in minutes, so do not divide it by 24", self.refused(awake, ("time awake", "minutes", "22:20 - 6:20"), ("hours", "hours", "step1 / 24")))
        self.assertIn("already in hours, so do not divide it by 60", self.refused("i work 3 hours a day", ("a week", "hours", "3 * 7"), ("hours", "hours", "step1 / 60")))
        shop = "The shop opens at 9 am and closes at 6 pm. I arrive at 4:30 pm. How long can I shop?"
        self.assertIn("9 hours is a length, and 16:30 is a time of day. For the time between two times of day, use only these two and no other step: 18:00 - 16:30",
                      self.refused(shop, ("open", "hours", "18:00 - 9:00"), ("time to shop", "hours", "step1 - 16:30")))
        self.assertIn("hours and RM do not fit together", self.refused("the train takes 2 hours and a ticket costs RM30. what do 4 cost?", ("cost", "RM", "4 * 30"), ("all", "RM", "step1 + 2:00")))
        self.assertEqual(self.shown("a trip costs RM500, and 2 more days cost 80 each", ("trip", "RM", "500"), ("all", "RM", "step1 + 2 * 80")), ["- All: 500 + 2 × 80 = RM660"])
        self.assertIn("a time and a number", self.refused("i work 4 hours and then 30 more", ("work", "hours", "4"), ("all", "minutes", "step1 + 30")))


    def test_only_dates_from_the_question(self):
        visa = "My visa starts on 10 January 2027 and is valid for 90 days. When does it end?"
        self.assertIn("2027-04-09 is not in the question", self.refused(visa, ("end", "", "2027-04-09")))          # the AI calculated it in its head
        for question, text, result in (
                (visa, "2027-01-10 + 90", "Saturday, 10 April 2027"),
                ("how many days are there in june 2027", "2027-06-30 - 2027-06-01 + 1", "30"),
                ("how many days until christmas", "2026-12-25 - today", "3"),
                ("my exam is next friday. how many days do i have", "2027-01-01 - today", "10"),
                ("i have to pay the rent on the 15th", "2027-01-15 - today", "24"),
                ("my trip is on 3/5/2027", "2027-05-03 - today", "132"),
                ("how many days are left in this year", "2026-12-31 - today", "9"),
                ("我明天开始学，学10天", "2026-12-23 + 10", "Saturday, 2 January 2027")):
            self.assertIn(result, self.result(question, "", text).split(" days")[0], question)
        for question, text in (("how many days until christmas", "2026-12-26 - today"), ("my exam is next friday", "2026-12-31 - today"), ("i pay on the 15th", "2027-01-16 - today"),
                               ("my trip takes 14 days", "2027-01-05 - today")):
            self.assertIn("is not in the question", self.refused(question, ("days", "days", text)), question)

    def test_impossible_results(self):
        books = "Lisa and Tom have 36 books. Half of them are from Lisa. How many books does Tom have?"
        self.assertIn("less than zero", self.refused(books, ("half", "", "36 / 2"), ("tom", "books", "step1 - 36")))
        self.assertEqual(self.result("it is 3 degrees, and it gets 8 degrees colder. what is the temperature", "", "3 - 8"), "−5")
        self.assertIn("Write one step with the two dates and the unit months",
                      self.refused("i have been here since 1 september 2024. how many months is that?", ("days", "days", "today - 2024-09-01"), ("months", "months", "step1 / 30")))
        self.assertEqual(self.result("how many months are 90 days", "months", "90 / 30"), "3 months")

        gym = "My gym costs RM90 a month. I go 3 times a week. How much do I pay for each visit?"
        self.assertIn("52 weeks are a whole year, but the question is about a month", self.refused(gym, ("price", "RM", "90 / (3 * 52)")))
        self.assertEqual(self.result(gym, "RM", "90 / (3 * 4)"), "RM7.50")
        self.assertEqual(self.result("i pay 90 a month and go 3 times a week for a whole year. how much is one visit", "RM", "90 * 12 / (3 * 52)"), "6.9231")
        museum = "A class of 35 students goes to the museum. A ticket costs RM8, and every tenth student is free. How much do they pay?"
        self.assertIn("3.5 students are not possible. Write floor(35 / 10) to get 3, or ceil(35 / 10) to get 4, whatever is right in this question.",
                      self.refused(museum, ("free students", "students", "35 / 10"), ("students who pay", "students", "35 - step1"), ("price", "RM", "step2 * 8")))
        for what in ("free students", "Number of free students", "students who are free", "number of students", "number of free tickets"):
            self.assertIn("Write floor(35 / 10) to get 3, or ceil(35 / 10) to get 4", self.refused(museum, (what, "", "35 / 10"), ("students who pay", "", "35 - step1"), ("price", "RM", "step2 * 8")), what)
        self.assertEqual(self.shown(museum, ("students who pay", "students", "35 - 3"), ("price", "RM", "step1 * 8"))[1], "- Price: 32 × 8 = RM256")
        film = "A film is 125 minutes long. How many hours and minutes is that?"
        self.assertIn("one step is enough: divide by 60", self.refused(film, ("hours", "hours", "125 / 60"), ("minutes", "minutes", "125 % 60")))
        self.assertEqual(self.result(film, "hours", "125 / 60"), "2 hours 5 minutes")
        self.assertIn("one step is enough", self.refused(film, ("hours", "hours", "125 / 60"), ("minutes", "minutes", "125 - step1 * 60")))
        self.assertEqual(self.result("a shirt costs 80 with 25% off", "", "80 - 80 * 25%"), "60")
        english = "I have been learning English since 1 September 2024. How many months is that?"
        self.assertEqual(self.result(english, "days", "today - 2024-09-01"), "27 months and 21 days (842 days)")          # the AI wrote days
        ticket = "My bus pass is valid for 30 days from 5 March 2027. What is the last day?"
        self.assertIn("does not ask about today. Use the date there (5 march 2027)", self.refused(ticket.lower(), ("last day", "", "today + 30")))
        self.assertEqual(self.result(ticket, "", "2027-03-05 + 30"), "Sunday, 4 April 2027")
        self.assertEqual(self.result("my 3rd exam is in 10 days. what day is that?", "", "today + 10"), "Friday, 1 January 2027")

    def test_the_right_order(self):
        train = "It is 22:30 now and my train leaves at 7:05 am. I need 1 hour in the morning. How long can I sleep?"
        self.assertIn("6:05 is on the next day. Write the later time first, and add a day to it: 6:05 + 24:00 - 22:30",
                      self.refused(train, ("get up", "", "7:05 - 1:00"), ("sleep", "hours", "22:30 - step1")))
        self.assertEqual(self.result("I woke up at 6:20 am and it is 10:20 pm now. How long have I been awake?", "hours", "22:20 - 6:20"), "16 hours")
        plan = "a phone plan costs 35 a month. another one costs 380 for the whole year. which one is cheaper and by how much"
        self.assertEqual(self.shown(plan, ("one month", "", "380 / 12"), ("difference", "", "step1 - 35"))[1], "- Difference: 35 − 31.6667 = 3.3333")
        shop = "I finish work at 6:45 pm and the shop closes at 9 pm. The bus takes 35 minutes. How much time do I have in the shop?"
        self.assertIn("The result is only the 35 minutes from the question, and the steps do not use 6:45 pm", self.refused(shop, ("bus", "", "21:00 - 0:35"), ("time", "minutes", "21:00 - step1")))
        self.assertIn("do not use 6:45 pm", self.refused(shop, ("start", "", "18:45"), ("bus", "", "21:00 - 0:35"), ("time", "minutes", "21:00 - step2")))          # step 3 does not use step 1
        self.assertEqual(self.result("I wait from 8:00 to 8:35, and the bus takes 35 minutes. how long do i wait", "minutes", "8:35 - 8:00"), "35 minutes")

    def test_more_than_plus_and_minus(self):
        museum = "A class of 35 students goes to the museum. A ticket costs RM8, and every tenth student is free. How much do they pay?"
        for free in ("floor(35 / 10)", "int(35 / 10)", "35 // 10", "math.floor(35 / 10)"):
            self.assertEqual(self.shown(museum, ("free students", "students", free), ("students who pay", "students", "35 - step1"), ("price", "RM", "step2 * 8")),
                             ["- Free students: 35 ÷ 10 = 3.5, rounded down to 3 students", "- Students who pay: 35 − 3 = 32 students", "- Price: 32 × 8 = RM256"], free)
        self.assertEqual(self.shown(museum, ("price", "RM", "(35 - floor(35 / 10)) * 8")), ["- Price: (35 − (35 ÷ 10, rounded down)) × 8 = RM256"])
        bus = "50 people go by bus. A bus has 20 seats. How many buses do they need?"
        self.assertEqual(self.shown(bus, ("buses", "buses", "ceil(50 / 20)")), ["- Buses: 50 ÷ 20 = 2.5, rounded up to 3 buses"])
        hours = [steps.work_out([{"what": "time", "unit": unit, "calculate": text}], "My battery is at 80%. It loses 8% every hour.")[0]
                 for unit, text in (("", "80 / 8"), ("hours", "80 / 8"), ("minutes", "80 / 8"), ("hours", "80 / 4"), ("days", "80 / 8"))]
        self.assertEqual([hours[0].agrees(each) for each in hours], [True, True, True, False, True])
        self.assertEqual([hours[1].agrees(each) for each in hours], [True, True, False, False, False])
        one, two = (steps.work_out([{"what": "buses", "unit": "buses", "calculate": text}], bus)[0] for text in ("ceil(50 / 20)", "50 / 20"))
        self.assertTrue(one.agrees(two))
        self.assertEqual(self.shown("60 people, 20 seats in a bus. How many buses?", ("buses", "buses", "ceil(60 / 20)")), ["- Buses: 60 ÷ 20 = 3 buses"])
        taxi = "26 friends go by taxi. 4 people can sit in one taxi. One taxi costs 15 ringgit. How much do they pay together?"
        for taxis in ("(26 + 4 - 1) / 4", "(26 + 4 - 1) // 4", "ceil(26 / 4)"):
            self.assertEqual(self.shown(taxi, ("taxis", "taxis", taxis), ("price", "RM", "step1 * 15")), ["- Taxis: 26 ÷ 4 = 6.5, rounded up to 7 taxis", "- Price: 7 × 15 = RM105"], taxis)
        coffee = "Every fifth coffee is free. A coffee costs 3 euros. How much do I pay for 12 coffees?"
        for what in ("free coffees", "number of free coffees", "coffees that are free"):
            self.assertIn("Write floor(12 / 5) to get 2,", self.refused(coffee, (what, "", "12 / 5"), ("coffees to pay", "", "12 - step1"), ("price", "euros", "step2 * 3")), what)
        wrong_numbers = ("cost without the discount", "euros", "12 * 3"), ("free coffees", "", "floor(12 / 5)"), ("coffees to pay", "", "12 - step1"), ("price", "euros", "step2 * 3")
        self.assertEqual(self.refused(coffee, *wrong_numbers), "Step 3 (12 - step1) is less than zero, and that can not be right here. Look at the numbers of the steps: step1 is cost without the discount.")
        self.assertIn("step1 is money (36 euros), and not a number of paid coffees", self.refused(coffee, *wrong_numbers[:2], ("number of paid coffees", "", "step1 - step2"), wrong_numbers[3]))
        self.assertEqual(self.shown(coffee, *wrong_numbers[:2], ("coffees to pay", "", "12 - step2"), ("price", "euros", "step3 * 3"))[-1], "- Price: 10 × 3 = 30 euros")
        self.assertEqual(self.result("It is 3 degrees. The temperature falls by 8 degrees and then goes up by 10. How cold is it?", "degrees", "3 - 8 + 10"), "5 degrees")
        self.assertEqual(self.shown("It is 3 degrees. The temperature falls by 8 degrees and then goes up by 10.", ("night", "degrees", "3 - 8"), ("day", "degrees", "step1 + 10"))[-1], "- Day: −5 + 10 = 5 degrees")
        self.assertEqual(self.shown("a ticket costs 12.50. how much are 3 tickets", ("cost of 3 tickets", "", "3 * 12.50")), ["- Cost of 3 tickets: 3 × 12.5 = 37.5"])
        self.assertEqual(self.shown("2 tickets cost 75. how much is one", ("cost of the tickets for one", "", "75 / 2")), ["- Cost of the tickets for one: 75 ÷ 2 = 37.5"])
        self.assertEqual(self.result("i read 47 pages a day. how many days for 600 pages", "", "600 / 47", "days needed"), "12.766 (12 is not enough, so 13)")
        for what, unit in (("tickets for 3 people", ""), ("tickets", "euros"), ("free time", "hours")):
            self.assertEqual(self.shown("3 tickets for 12.50 each, and 2 drinks for 3", (what, unit, "3 * 12.50" if unit != "hours" else "3 / 2"), ("all", unit, "step1 + 2 * 3" if unit != "hours" else "step1 + 2"))[0].count("not"), 0)
        self.assertEqual(self.result("I read 3 pages in 8 minutes. How many pages do I read in 1 hour?", "pages", "3 / 8 * 60"), "22.5 pages")
        room = "A square room has an area of 36 square metres. How long is one side?"
        for side in ("sqrt(36)", "36 ** 0.5", "36 ** (1/2)", "math.sqrt(36)"):
            self.assertEqual(self.shown(room, ("side", "metres", side)), ["- Side: √36 = 6 metres"], side)
        self.assertEqual(self.result("I have 50 sweets for 8 children. How many sweets are left?", "sweets", "50 % 8"), "2 sweets")
        self.assertEqual(self.result("10 euros for 3 people. How much is that for each of them?", "", "round(10 / 3, 2)"), "3.3333")
        self.assertIn("one step is enough: divide by 60", self.refused("A film is 125 minutes long. How many hours and minutes is that?", ("hours", "hours", "125 // 60")))
        self.assertEqual(self.result("How many days since 1 September 2024?", "days", "(today - 2024-09-01).days"), "842 days (120 weeks and 2 days)")
        for bad in ("open(3)", "print(35)", "floor(35, 10, 2)", "ceil()", "35 ** 9", "exec(35)", "__import__(35)", "floor.x(35)", "35and 8"):
            self.assertIsNone(steps.work_out([{"what": "price", "unit": "", "calculate": bad}], museum)[0], bad)

    def test_a_time_of_day_is_no_length(self):
        sleep = "I slept from 11 pm to 5:45 am. I want 8 hours of sleep every night. How much sleep did I miss?"
        start = ("end", "", "5:45 + 24:00"), ("sleep", "hours", "step1 - 23:00")
        self.assertIn("step1 is a time of day (5:45 on the next day). The length is in step2 (6 hours 45 minutes), so use step2", self.refused(sleep, *start, ("missing", "hours", "8 - step1")))
        self.assertEqual(self.shown(sleep, *start, ("missing", "hours", "8 - step2"))[-1], "- Missing: 8 hours − 6 hours 45 minutes = 1 hour 15 minutes")

        night = "I go to bed at 10:45 pm and my alarm rings at 6:30 am. It takes me 15 minutes to fall asleep. How long do I sleep?"
        bed = ("bed", "", "22:45"), ("time in bed", "hours", "6:30 + 24:00 - 22:45")
        self.assertIn("a time of day (22:30). The length is in step2 (7 hours 45 minutes), so use step2 there.", self.refused(night, *bed, ("sleep", "", "step1 - 0:15")))
        self.assertEqual(self.shown(night, *bed, ("sleep", "hours", "step2 - 0:15"))[-1], "- Sleep: 7 hours 45 minutes − 15 minutes = 7 hours 30 minutes")
        film = "The film starts at 7:40 pm. It has 3 parts of 40 minutes. How long is it?"
        self.assertIn("Add the step that is still missing.", self.refused(film, ("film", "minutes", "3 * 40"), ("end", "", "19:40 + step1")))

    def test_forward_or_back_in_time(self):
        plane = "My plane lands at 23:40. I need 45 minutes at the airport and 50 minutes by taxi. When am I at the hotel?"
        self.assertIn("One step goes forward in time, and another one goes back.", self.refused(plane, ("in the taxi", "", "23:40 + 0:45"), ("at the hotel", "", "step1 - 0:50")))
        self.assertEqual(self.shown(plane, ("in the taxi", "", "23:40 + 0:45"), ("at the hotel", "", "step1 + 0:50"))[-1], "- At the hotel: 0:25 on the next day + 50 minutes = 1:15 on the next day")
        film = "The film starts at 20:00 and takes 2 hours. I leave 10 minutes before the end. When do I leave?"
        self.assertEqual(self.result(film, "", "20:00 + 2:00 - 0:10"), "21:50")
        self.assertEqual(self.result("I get up at 7:00 and need 8 hours of sleep and 30 minutes to read. When do I go to bed?", "", "7:00 + 24:00 - 8:00 - 0:30"), "22:30")
        self.assertEqual(self.result("I get up at 7:00 and need 8 hours of sleep and 30 minutes to read. When do I go to bed?", "", "7:00 - (8:00 + 0:30)"), "22:30 on the day before")

    def test_only_the_dates_in_the_question(self):
        book = "I have to read a 320-page book before 15 January 2027. How many pages do I have to read every day from today?"
        for wrong in ("2027-01-01", "2027-01-31", "2027-01-14"):          # there is only one date in January
            self.assertEqual(self.shown(book, ("days", "days", f"{wrong} - today"), ("pages", "pages", "320 / step1"))[0],
                             "- Days: 15 January 2027 − 22 December 2026 = 24 days (3 weeks and 3 days)", wrong)
        self.assertEqual(self.result("我1月15日考试，还有几天？", "days", "2027-01-31 - today"), "24 days (3 weeks and 3 days)")
        for question in ("How many days are there between January 3 and 15 January 2027?", "How many days until 15 February 2027?"):
            self.assertIn("2027-01-20 is not in the question", self.refused(question, ("days", "days", "2027-01-20 - today")))
        self.assertEqual(steps._days_in("from 3rd of March to May 4, and 15 january 2027, 5月 6日, in June 2027"), {(3, 3), (5, 4), (1, 15), (5, 6)})
        self.assertEqual(self.result(book, "days", "2027-01-15 - today"), "24 days (3 weeks and 3 days)")
        self.assertEqual(self.result("How many days are there from 15 January 2027 to the end of the month?", "days", "2027-01-31 - 2027-01-15"), "16 days (2 weeks and 2 days)")
        self.assertEqual(self.result("I was born in May 2009, and my sister on 3 June 2011. How many days are between us?", "days", "2011-06-03 - 2009-05-01"), "763 days")

    def test_equal_parts(self):
        lisa = "Lisa has twice as many books as Tom. Together they have 36 books. How many books does Tom have?"
        self.assertIn("So 36 are 3 parts. Start with one part: 36 / 3.", self.refused(lisa, ("half", "books", "36 / 2"), ("books of Tom", "books", "step1 / 2")))
        self.assertIn("Start with one part: 36 / 3.", self.refused(lisa, ("all", "books", "36"), ("tom", "books", "step1 - step2"), ("books of Tom", "books", "step2 / 2")))
        self.assertEqual(self.result(lisa, "books", "36 / 3"), "12 books")
        self.assertEqual(steps.left_out([{"what": "", "unit": "", "calculate": "54 / 3"}], "Two tickets cost 54 dollars together. One costs twice as much as the other."), [])
        self.assertEqual(self.result(lisa, "books", "36 / (2 + 1) * 2"), "24 books")
        mother = "My mother is 4 times as old as me. Together we are 50 years old. How old is my mother?"
        self.assertEqual(self.shown(mother, ("my age", "years", "50 / 5"), ("age of my mother", "years", "step1 * 4"))[1], "- Age of my mother: 10 × 4 = 40 years")
        for question, total, times in (("Two tickets cost 54 dollars together. One ticket costs twice as much as the other. How much is the cheaper one?", 54, 2),
                                       ("Two bags weigh 40.5 kg together. One is three times as heavy as the other. How heavy is the lighter one?", 40.5, 3),
                                       ("My dad is 4 times as old as me, and together we are 50 years old. How old am I?", 50, 4),
                                       ("Tom has half as many books as Lisa. In total they have 36 books. How many books does Lisa have?", 36, 2),
                                       ("A coat costs double the price of a shirt. Together they cost 90. How much is the shirt?", 90, 2),
                                       ("小明的书是小红的3倍，他们一共有48本书。小红有几本？", 48, 3), ("小明的书是小红的两倍，他们一共有48本书。小红有几本？", 48, 2)):
            self.assertEqual(steps._parts(question), (total, times), question)
        for question in ("A cap costs 15, and a shirt costs twice as much as the cap. How much do they cost together?", "I go to the gym three times a week. Together we pay 90.",
                         "A shirt costs twice as much as a cap. The cap costs 15. Together with the bag I pay 100. How much is the bag?", "Two tickets cost 54 dollars together. How much is one?",
                         "Lisa and Tom have 36 books together. Half the books are from Lisa. How many are from Tom?", "We eat half as a snack. Together we are 4 people."):
            self.assertIsNone(steps._parts(question), question)

    def test_a_mistake_in_a_step_that_nothing_uses(self):
        sleep = "I slept from 11 pm to 5:45 am. I want 8 hours of sleep every night. How much sleep did I miss?"
        self.assertEqual(self.shown(sleep, ("sleep", "hours", "5:45 + 24:00 - 23:00"), ("less", "hours", "step1 - 0:45"), ("missed", "hours", "8 - step1")),
                         ["- Sleep: 5:45 + 24:00 − 23:00 = 6 hours 45 minutes", "- Missed: 8 hours − 6 hours 45 minutes = 1 hour 15 minutes"])
        self.assertIn("Step 2 (step1 - 0:45)", self.refused(sleep, ("sleep", "hours", "5:45 + 24:00 - 23:00"), ("less", "hours", "step1 - 0:45"), ("missed", "hours", "8 - step2")))

    def test_another_day_than_today(self):
        for question in ("If today is Monday, what day is it in 10 days?", "it's monday today. what day is it in 10 days?", "今天是星期一，10天后是星期几？"):
            self.assertEqual(self.shown(question, ("day", "", "today + 10")), ["- Day: Monday + 10 days = Thursday"], question)

    def test_the_time_now(self):
        lesson = "My class starts at 9:30 and lasts 1 hour 20 minutes. When does it finish?"
        self.assertIn("does not ask about the time now. Use the times there (9:30, 21:30) or a step", self.refused(lesson, ("length", "hours", "1:20"), ("end", "", "now + step1")))
        self.assertEqual(self.result(lesson, "", "9:30 + 1:20"), "10:50")


class Comparing(unittest.TestCase):
    def test_the_same_result_in_another_form(self):
        visa = "My visa starts on 10 January 2027 and is valid for 90 days. When does it end?"
        self.assertTrue(work(visa, ("end", "", "2027-01-10 + 90"))[0].agrees(work(visa, ("last day", "", "90 + 2027-01-10"))[0]))
        self.assertFalse(work(visa, ("end", "", "2027-01-10 + 90"))[0].agrees(work(visa, ("end", "", "2027-01-10 + 90 - 1"))[0]))          # one day is a different result
        eggs, time, order = "can i buy 24 eggs for 0.55 each with 15 dollars", "i study from 2 pm to 3:30 pm", "Anna is older than Ben, and Dan is older than Anna"
        for question, one, two in (
                (time, ("a", "hours", "15:30 - 14:00"), ("b", "minutes", "15:30 - 14:00")), (time, ("a", "hours", "15:30 - 14:00"), ("b", "", "3 * 30")),
                (eggs, ("enough", "", "24 * 0.55 <= 15"), ("enough", "", "15 >= 24 * 0.55")), (order, ("oldest first", "Dan, Anna, Ben"), ("youngest first", "Ben, Anna, Dan")),
                ("a costs 3 and b costs 4", ("which is cheaper", "", "3 < 4"), ("which is cheaper", "", "4 > 3")), ("35 or 31", ("difference", "", "31 - 35"), ("difference", "", "35 - 31"))):
            self.assertTrue(work(question, one)[0].agrees(work(question, two)[0]), (one, two))
        for question, one, two in (
                (time, ("a", "hours", "15:30 - 14:00"), ("b", "", "15:30")), (eggs, ("enough", "", "24 * 0.55 <= 15"), ("price", "", "24 * 0.55")),
                (order, ("oldest first", "Dan, Anna, Ben"), ("oldest first", "Anna, Dan, Ben")), (eggs, ("price", "", "24 * 0.55"), ("price", "", "24 * 0.55 + 1"))):
            self.assertFalse(work(question, one)[0].agrees(work(question, two)[0]), (one, two))


class LeftOut(unittest.TestCase):
    def test_a_chinese_discount(self):
        for question, text in (("一张票 45 元，学生打八折", "一张票 45 元，学生打八折 (pay 80% of the price)"), ("打85折", "打85折 (pay 85% of the price)"),
                               ("打8.5折", "打8.5折 (pay 85% of the price)"), ("七五折的书", "七五折 (pay 75% of the price)的书"), ("20% off", "20% off")):
            self.assertEqual(steps.clearer(question), text)
        worked, _ = work(steps.clearer("一张票 45 元，学生打八折，3 个学生要付多少钱？"), ("price", "元", "45 * 80/100 * 3"))
        self.assertEqual(worked.last, "Price: 108 元")

    def test_a_chinese_time(self):
        for question, text in (("飞机上午9点40分起飞", "飞机上午9:40起飞"), ("下午3点开始", "下午15:00开始"), ("下午三点半见", "下午15:30见"), ("晚上十点四十五分睡觉", "晚上22:45睡觉"), ("8点一刻", "8:15"),
                               ("两点零五分", "2:05"), ("晚上12点睡，早上7点起床", "晚上0:00睡，早上7:00起床"), ("中午12点到1点", "中午12:00到1:00"), ("中午一点", "中午13:00"), ("7点25到校", "7:25到校"),
                               ("我想多睡一点", "我想多睡一点"), ("晚上一点睡", "晚上1:00睡"), ("今晚八点", "今晚20:00"), ("二十点见", "二十点见"), ("二十点半", "20:30"), ("7.5点", "7.5点"),
                               ("凌晨两点", "凌晨2:00"), ("十二点钟", "12:00")):
            self.assertEqual(steps.clearer(question), text)
        worked, problem = work(steps.clearer("飞机上午9点40分起飞，飞行3小时50分钟，几点到？"), ("flight", "", "3:50"), ("arrival", "", "9:40 + step1"))
        self.assertEqual((worked and worked.last, problem), ("Arrival: 13:30", ""))

    def left_out(self, question, *calculations):
        return steps.left_out([{"what": "", "unit": "", "calculate": text} for text in calculations], question)

    def test_notices_a_forgotten_part(self):
        walk = "It takes me 25 minutes to walk to school, and school starts at 7:40. When should I leave if I want to be 10 minutes early?"
        self.assertEqual(self.left_out(walk, "7:40 - 0:10"), ["25 minutes"])
        self.assertEqual(self.left_out(walk, "7:40"), ["25 minutes", "10 minutes"])
        self.assertEqual(self.left_out("my train leaves at 7:05 and i need 1.5 hours in the morning", "7:05 - 1:30", "7:05 + 24:00 - now"), ["1.5 hours"])          # step 2 does not use step 1
        self.assertEqual(self.left_out("The trip takes 1 hour 15 minutes, and my flight leaves at 14:30.", "14:30"), ["1 hour 15 minutes"])
        self.assertEqual(self.left_out("I work from 8 am to 4 pm with 1 hour for lunch", "16:00 - 8:00"), ["1 hour"])
        for question, calculations, forgotten in (
                ("three friends pay 60 and 2 of them also pay 5 for a taxi", ("60 / 3", "step1 + 5"), "2"),
                ("i pay 80 and get 15% off", ("80 * 2",), "15"),
                ("3/4 of 32 students passed", ("32 - 10",), "3/4")):
            self.assertEqual(self.left_out(question, *calculations), [forgotten], question)

    def test_knows_the_same_number_in_another_form(self):
        for question, *calculations in (
                ("It takes me 25 minutes to walk to school, and school starts at 7:40. I want to be 10 minutes early.", "7:40 - 0:10", "step1 - 25"),
                ("the trip takes 1 hour 15 minutes and starts at 2:30 pm", "14:30 + 1:15"),
                ("i study from 11:45 pm to 6:20 am with a break of 30 minutes", "6:20 + 24:00 - 23:45", "step1 - 0.5"),
                ("a shirt costs RM1,280 with 25% off and 6% tax", "1280 * 0.75", "step1 * 1.06"),
                ("a 500 g pack costs 3.20 and a 2 kg pack costs 11", "3.20 / 0.5", "11 / 2", "step1 < step2"),
                ("one egg costs 55 cents. can i buy 2 dozen eggs with RM15?", "24 * 0.55", "step1 <= 15"),
                ("420 pages in 2 weeks", "420 / 14"),
                ("我下午3点开始看书，看了2个半小时，几点结束？", "15:00 + 2.5"), ("we stay for 4 and a half hours from 9 pm", "21:00 + 4:30"), ("4 and a half hours from 9 pm", "4 * 60 + 30", "21:00 + step1"),
                ("3/4 of 32 students passed", "32 / 4"),
                ("I was born on 5 May 2009. How old am I in 2030?", "2030-05-05 - 2009-05-05"),
                ("my exam is on february 14th, 2027 and my 2nd one is on 3/5/2027", "2027-02-14 - today"),
                ("a book has 300 pages and 1 page takes 2 minutes", "300 * 2")):
            self.assertEqual(self.left_out(question, *calculations), [], question)
        self.assertEqual(steps.left_out([{"what": "the order", "fact": "2 red, 3 blue"}], "2 red balls and 3 blue balls"), [])


class Checking(unittest.TestCase):
    def same(self, question, worked, *texts):
        for text in texts:
            self.assertEqual(steps.checked(text, question, worked), text)

    def replaced(self, question, worked, *texts):
        for text in texts:
            self.assertEqual(steps.checked(text, question, worked), f"{worked.last}.", text)

    def test_numbers_in_the_sentence_of_the_ai(self):
        flight = "My flight leaves at 14:30. I must be there 3 hours before, and the trip takes 1 hour 15 minutes."
        worked, _ = work(flight, ("arrive at the airport", "", "14:30 - 3:00"), ("leave home", "", "step1 - 1:15"))
        self.same(flight, worked, "You should leave home at 10:15.", "Leave at 10:15 am, so you arrive at 11:30.", "Your flight leaves at 2:30 pm, so leave at 10:15.")
        self.replaced(flight, worked, "Arrive at 3:00 and leave at 10:15.", "Leave home at 10:45.", "You need 4 hours and 20 minutes.")
        self.same("my class starts at 8 am", worked, "It starts at 8:00.")
        phone = "my phone costs 1899 and i save 150 every month"
        worked, _ = work(phone, ("time needed", "months", "1899 / 150"))
        self.same(phone, worked, "You need 13 months.", "You need about 12.7 months to save 1,899.", "You need thirteen months.")
        self.replaced(phone, worked, "You need 11 months.")

    def test_a_chinese_sentence_does_not_stay(self):
        question = "如果我每天背15个单词，背完600个单词要多少天？"
        worked, _ = work(question, ("days needed", "days", "600 / 15"))
        self.replaced(question, worked, "需要 40 天。")
        self.same(question, worked, "You need 40 days.", "小明 needs 40 days.")

    def test_the_right_part_of_an_explanation_stays(self):
        shirt = "a shirt costs RM80 and i get 25% off"
        worked, _ = work(shirt, ("price", "RM", "80 * (1 - 25/100)"))
        self.assertEqual(steps.checked("You pay RM60.\n\nTake 25% off the price. That is RM15.50, so you save a lot.", shirt, worked), "You pay RM60.\n\nTake 25% off the price.")

    def test_yes_and_no(self):
        eggs = "one egg costs 55 cents. can i buy 2 dozen eggs with RM15?"
        worked, _ = work(eggs, ("2 dozen eggs", "RM", "2 * 12 * 0.55"), ("is it enough", "", "step1 <= 15"))
        self.assertEqual(worked.last, "Is it enough? Yes, because 13.2 is less than 15")
        self.same(eggs, worked, "Yes, you can buy them for RM13.20.", "You can buy them for RM13.20.")
        self.replaced(eggs, worked, "No, you cannot buy them, because they cost RM13.20.")

    def test_money_that_nobody_named(self):
        question = "a book and a pen cost 12 together. the book costs 10 more than the pen. how much is the pen?"
        worked, _ = work(question, ("price of the pen", "", "(12 - 10) / 2"))
        for text in ("The pen costs 1 yuan.", "The pen costs $1.", "The pen costs RM1.", "The pen costs S$1.", "The pen costs 1."):
            self.assertEqual(steps.checked(text, question, worked), "The pen costs 1.")
        self.same(question.replace("12", "12 dollars"), worked, "The pen costs $1.")
        self.same("一本书和一支笔一共12元，书比笔贵10元。笔多少钱？", worked, "The pen costs 1 yuan.")


if __name__ == "__main__":
    unittest.main()
