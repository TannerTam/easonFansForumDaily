from selenium import webdriver
from selenium.webdriver.chrome.service import Service
from selenium.webdriver.firefox.service import Service as FirefoxService
from selenium.webdriver.common.by import By
from selenium.webdriver.common.keys import Keys
from selenium.webdriver.support.ui import WebDriverWait
from selenium.webdriver.support import expected_conditions as EC
from selenium.webdriver.chrome.options import Options
from selenium.common.exceptions import TimeoutException
from time import sleep
import re
import os
import argparse
import json
import time
from PIL import Image
from io import BytesIO
import pytesseract
import base64
import shutil

import smtplib
from email.mime.text import MIMEText
from email.header import Header
from email.utils import formataddr
import io
import sys
from functools import partial
from datetime import datetime, timedelta, timezone
from bs4 import BeautifulSoup
from openai import OpenAI
from question_bank import QuestionBank

username = None
password = None
mail_user = None
mail_pass = None
api_key = None

def login(driver):
    try:
        driver.get("https://www.easonfans.com/FORUM/member.php?mod=logging&action=login")

        # verify_img = WebDriverWait(driver, 5).until(
        #     EC.presence_of_element_located((By.CLASS_NAME, "verifyimg"))
        # )

        # img_url = verify_img.get_attribute("src")

        # base64_data = img_url.split(',')[1]

        # image_data = base64.b64decode(base64_data)
        # image = Image.open(BytesIO(image_data))

        # image.save("debug_verify_code.png")
        # print("[调试] 验证码图片已保存为 debug_verify_code.png")

        # code = pytesseract.image_to_string(image)
        # print(f"识别的验证码: {code.strip()}")
        # input_box = driver.find_element(By.ID, "intext")
        # input_box.send_keys(code)

        # 填写登录表单
        # 站点的访问检查会自动刷新，等登录表单可见后再填写。
        username_input = WebDriverWait(driver, 30).until(
            EC.visibility_of_element_located((By.NAME, "username"))
        )
        username_input.send_keys(username)
        driver.find_element(By.NAME, "password").send_keys(password)
        driver.find_element(By.NAME, "loginsubmit").click()

        # 检查是否登录成功
        WebDriverWait(driver, 10).until(
            EC.presence_of_element_located((By.ID, "umLogin"))
        )
        print("登录成功！")
        return True

    except Exception as e:
        if isinstance(e, TimeoutException) and driver.title == "attackevasive_4_subject":
            print("论坛仍停留在访问检查页，未能进入登录表单。")
        else:
            print(f"登录过程中出现错误（{type(e).__name__}）。")
        return False

def read_signin_status(driver):
    soup = BeautifulSoup(driver.page_source, "html.parser")
    text = soup.get_text(" ", strip=True)
    if "您今天还没有签到" in text:
        return "pending"
    if re.search(r"(?:今天|今日)\s*已(?:经)?\s*签到", text):
        return "signed"
    for status in soup.select(".font"):
        if re.fullmatch(r"您的签到排名\s*[:：]\s*\d+", status.get_text(" ", strip=True)):
            return "signed"
    if "插件不存在或已关闭" in text:
        return "unavailable"
    return None


def signin(driver):
    driver.get("https://www.easonfans.com/forum/plugin.php?id=k_misign:sign")
    wait = WebDriverWait(driver, 30)
    try:
        status = wait.until(read_signin_status)
        if status == "signed":
            print("今天已签到。")
            return
        if status == "unavailable":
            print("论坛提示签到插件不存在或已关闭，跳过签到。")
            return

        button = wait.until(EC.element_to_be_clickable(
            (By.CSS_SELECTOR, '#JD_sign[href*="operation=qiandao"]')
        ))
        button.click()
        # 插件通过 AJAX 签到，随后刷新页面。
        wait.until(lambda current: read_signin_status(current) == "signed")
        print("签到成功！")
    except TimeoutException:
        print("未能确认签到状态。")


def question(driver):
    base_url = "https://www.easonfans.com/forum/plugin.php?id=ahome_dayquestion:index"
    global _api_call_count
    _api_call_count = 0
    MAX_API_CALLS = 3  # 单次运行最大 API 调用次数
    bank = QuestionBank()
    pending_attempt = None

    driver.get(base_url)
    try:
        WebDriverWait(driver, 10).until(
            lambda current: read_question_progress(current.page_source)
        )
    except Exception as e:
        print(f"页面加载失败: {e}")

    try:
        initial_answer, initial_correct = read_answer_stats(driver.page_source) or (0, 0)
        # print(f"初始累计答题：{initial_answer}, 初始累计答对：{initial_correct}")
    except Exception as e:
        print(f"无法提取初始答题信息: {e}")
        initial_answer = 0
        initial_correct = 0

    previous_participated = -1
    while True:
        driver.get(base_url)
        try:
            # 等待参与次数元素出现
            participated, total = WebDriverWait(driver, 10).until(
                lambda current: read_question_progress(current.page_source)
            )
        except Exception as e:
            print(f"页面加载失败: {e}")
            break

        if pending_attempt is not None:
            correct = bank.resolve(pending_attempt, read_answer_stats(driver.page_source))
            print("上一题结果：" + ("正确" if correct is True else "错误" if correct is False else "未确认"))
            pending_attempt = None
            if correct is None:
                print("无法确认提交结果，已保留记录并停止本次答题，避免重复提交。")
                break

        # 答题成功：当前 participated 比上一轮 +1 时，重置 API 计数
        if previous_participated >= 0 and participated == previous_participated + 1:
            _api_call_count = 0
        previous_participated = participated

        if participated >= total:
            try:
                final_answer, final_correct = read_answer_stats(driver.page_source) or (initial_answer, initial_correct)
            except Exception as e:
                print(f"无法提取最终答题信息: {e}")
                final_answer = initial_answer
                final_correct = initial_correct
            
            if final_answer != initial_answer and initial_answer != 0:
                correct_rate = (final_correct - initial_correct)/(final_answer-initial_answer)
                correct_rate_percent = correct_rate * 100
                print(f"今日答题已完成，答题正确率 {correct_rate_percent:.2f}%。总正确数/答题数：{final_correct}/{final_answer}。")
            else:
                print(f"今日答题已完成。总正确数/答题数：{final_correct}/{final_answer}。")
            break
        
        try:
            WebDriverWait(driver, 10).until(
                EC.element_to_be_clickable((By.XPATH, "//button[@name='submit'][@value='true']"))
            )
            pending_attempt = answer_question(driver, participated, _api_call_count, bank, MAX_API_CALLS)
            if pending_attempt is None:
                break
        except TimeoutException:
            print(f"第 {participated + 1} 题的选项或提交按钮未就绪，停止本次答题。")
            break
        except ValueError as e:
            print(f"无法读取第 {participated + 1} 题：{e}")
            break


def read_question_progress(html):
    soup = BeautifulSoup(html, 'html.parser')
    text = soup.get_text(' ', strip=True)
    match = re.search(r"已答题\s*\(\s*(\d+)\s*/\s*(\d+)\s*\)", text)
    if match is None and (legacy_progress := soup.find(id="inner")):
        match = re.search(r"\((\d+)/(\d+)\)", legacy_progress.get_text())
    if match is not None:
        return tuple(map(int, match.groups()))

def read_answer_stats(html):
    text = BeautifulSoup(html, 'html.parser').get_text(' ', strip=True)
    answered = re.search(r"累计答题\s*[:：]\s*(\d+)", text)
    correct = re.search(r"累计答对\s*[:：]\s*(\d+)", text)
    if answered is None or correct is None:
        return None
    return [int(answered.group(1)), int(correct.group(1))]


def answer_question(driver, question_number, option_index=0, bank=None, max_api_calls=3):
    """优先复用正确答案，其次选择有出处的线索，最后使用 API 和备选逻辑。"""
    if bank is None:
        bank = QuestionBank()
    question_text, options = extract_question(driver)
    label, remaining = bank.lookup(question_text, options)
    source = "question_bank"
    if label is not None:
        print(f"命中题库正确答案: {label}")
    else:
        label = bank.lookup_hint(question_text, options, remaining)
        if label is not None:
            source = "answer_hint"
            print(f"使用有出处但尚未判分的答案: {label}")
    if label is None:
        if not remaining:
            print("当前题目的所有选项均有错误记录，停止答题，请检查题库。")
            return None
        if globals().get('_api_call_count', 0) >= max_api_calls:
            print(f"API 调用已达 {max_api_calls} 次，跳过后续答题")
            return None
        if len(remaining) != len(options):
            print(f"题库已排除 {len(options) - len(remaining)} 个错误选项。")
        label = get_answer_from_api(build_prompt(question_text=question_text, options=remaining))
        source = "api"
        allowed_labels = [option_label for option_label, _ in remaining]
        if label not in allowed_labels:
            label = allowed_labels[option_index % len(allowed_labels)]
            source = "fallback"
            print(f"API 返回异常或已排除的选项，使用备选选项（第 {option_index + 1} 次）: {label}")
    WebDriverWait(driver, 10).until(EC.element_to_be_clickable((By.ID, label))).click()
    submit = WebDriverWait(driver, 10).until(
        EC.element_to_be_clickable((By.XPATH, "//button[@name='submit'][@value='true']"))
    )
    attempt = bank.record(question_text, options, label, source, read_answer_stats(driver.page_source))
    try:
        submit.click()
    except Exception:
        # 点击异常也可能已发出请求；保留未知记录，交给下一轮刷新确认。
        print("提交点击出现异常，将刷新页面确认结果。")
        return attempt
    try:
        # 等待跳转或 AJAX 统计刷新，避免立即导航打断提交请求。
        WebDriverWait(driver, 10).until(
            lambda current: EC.staleness_of(submit)(current)
            or (attempt["before"] is not None
                and (stats := read_answer_stats(current.page_source)) is not None
                and stats[0] > attempt["before"][0])
        )
    except TimeoutException:
        pass  # 下一轮重新加载页面后以累计统计判定。
    except Exception as e:
        print(f"等待提交结果时出现异常（{type(e).__name__}），将刷新确认。")
    print(f"已提交第 {question_number + 1} 题，等待确认结果")
    return attempt

def extract_question(driver):
    # 获取页面 HTML 内容
    html = driver.page_source
    soup = BeautifulSoup(html, 'html.parser')

    # 1. 提取题目内容
    b_tag = soup.find('b', string=lambda s: s and '【题目】' in s)
    if b_tag is None:
        raise ValueError("页面中未找到题目")

    # b标签的父节点通常是font或span，拿父节点的所有文本内容
    parent_tag = b_tag.parent

    # 拿父标签内全部文本，去除【题目】及前后空白符
    full_text = parent_tag.get_text(separator='', strip=True)
    full_text = full_text.replace('【题目】', '').replace('\xa0', ' ').strip()

    # 2. 提取选项内容（ID 和 文本）
    options = []
    option_divs = soup.find_all('div', class_='qs_option')
    for div in option_divs:
        input_tag = div.find('input')
        label = input_tag.get('id') if input_tag else 'unknown'
        # 取整段文本，剔除 &nbsp;&nbsp; 或空格
        raw_text = div.get_text(strip=True).replace('\xa0', ' ')
        # 只去掉标签前缀，保留英文答案等内容中的空格。
        text = re.sub(r'^(?:a[1-4]|[A-Da-d]|[1-4])[.、:：)）]\s*|^'
                      + re.escape(label) + r'\s+', '', raw_text).strip()
        options.append((label, text))

    if not options or any(label not in ('a1', 'a2', 'a3', 'a4') for label, _ in options):
        raise ValueError("页面中未找到有效选项")
    return full_text, options


def build_prompt(driver=None, *, question_text=None, options=None):
    if driver is not None:
        question_text, options = extract_question(driver)
    # 3. 构建 prompt
    prompt = f"题目：{question_text}\n\n选项：\n"
    for label, text in options:
        prompt += f"{label}. {text}\n"
    prompt += "\n请从上述选项中选择一个最合理的答案，并只返回选项标签。"

    return prompt

def get_answer_from_api(prompt):
    """单次调用 API，成功返回 a1-a4，失败返回 None。"""
    global _api_call_count
    _api_call_count += 1

    app_id = 'a28c65816de34018acb4dc1a3c19dbab'
    base_url = f'https://dashscope.aliyuncs.com/api/v2/apps/agent/{app_id}/compatible-mode/v1/'
    client = OpenAI(api_key=api_key, base_url=base_url)
    valid_options = ['a1', 'a2', 'a3', 'a4']

    try:
        response = client.responses.create(input=prompt)
    except Exception as e:
        print(f"API 调用失败（{type(e).__name__}）: {e}")
        return None

    raw_text = None
    if hasattr(response, 'output') and hasattr(response.output, 'text'):
        raw_text = response.output.text
    elif hasattr(response, 'output_text'):
        raw_text = response.output_text
    elif hasattr(response, 'choices') and response.choices:
        raw_text = getattr(response.choices[0].message, 'content', None) or getattr(response.choices[0], 'content', None)
    if not raw_text:
        print("API 未返回有效内容")
        return None

    match = re.search(r'\ba[1-4]\b', raw_text)
    label = (match.group(0).strip() if match else None)
    if label and label in valid_options:
        print(f"API 返回的答案标签: {label}")
        return label
    print(f"API 未返回有效结果或结果不在合法选项中（{raw_text[:50] if raw_text else '无'}...）")
    return None

def check_free_lottery(driver):
    driver.get("https://www.easonfans.com/forum/plugin.php?id=gplayconstellation:front")
    try:
        # 等待并检查是否还有剩余的免费抽奖次数
        remaining = WebDriverWait(driver, 10).until(
            lambda current: re.search(r"今日剩余免费次数\s*[:：]\s*(\d+)\s*次",
                                      BeautifulSoup(current.page_source, 'html.parser').get_text(' ', strip=True))
        )
        return int(remaining.group(1)) > 0
    except TimeoutException:
        return None

def lottery(driver):
    free_lottery = check_free_lottery(driver)
    if free_lottery is None:
        print("无法确认免费抽奖次数，跳过抽奖。")
        return
    if not free_lottery:
        print("今天已免费抽奖。")
        return

    # 等待抽奖按钮可点击并点击
    
    try:
        WebDriverWait(driver, 10).until(
            EC.element_to_be_clickable((By.ID, "pointlevel"))
        ).click()
        print("开始免费抽奖。")
        sleep(5)  # 等待抽奖结果

        # 重新检查是否抽奖成功
        free_lottery = check_free_lottery(driver)
        if free_lottery is False:
            print("免费抽奖成功！")
        elif free_lottery is None:
            print("无法确认抽奖结果。")
        else:
            print("免费抽奖失败。")
    except Exception as e:
        print(f"抽奖过程中出现错误。")

def getMoney(driver):
    driver.get("https://www.easonfans.com/forum/home.php?mod=spacecp&ac=credit&showcredit=1")
    try:
        money_element = WebDriverWait(driver, 10).until(
            EC.presence_of_element_located((By.XPATH, "//li[@class='xi1 cl']"))
        )
        money_text = money_element.text
        money_amount = [int(s) for s in money_text.split() if s.isdigit()][0]  # 提取数字并假设第一个数字为金钱数额
        return money_amount
    except Exception as e:
        print(f"获取金钱失败。")
        return 0
    
def sendEmail(msg):
    sender = receiver = mail_user
    message = MIMEText(msg, 'plain', 'utf-8')
    message['From'] = formataddr(("Daily mission Assitance", sender))
    message['To'] = formataddr(("Tanner", receiver))
    message['Subject'] = Header('签到脚本运行报告', 'utf-8')
    try:
        server=smtplib.SMTP_SSL("smtp.qq.com", 465)
        server.login(mail_user,mail_pass)  
        server.sendmail(sender,[receiver],message.as_string())
        print ("邮件发送成功。")
        server.quit()  # 关闭连接
    except smtplib.SMTPException as e:
        print(f"邮件发送失败。")

class TeeOutput:
    """同时写入控制台和缓冲区，实现实时输出且保留内容用于邮件"""
    def __init__(self, console, buffer):
        self.console = console
        self.buffer = buffer

    def write(self, data):
        self.console.write(data)
        self.buffer.write(data)

    def flush(self):
        self.console.flush()
        self.buffer.flush()

def capture_output(func, tee=False):
    # tee=True：同时输出到控制台和缓冲区（实时看到 print）
    # tee=False：只写入缓冲区（用于远程无界面时发邮件）
    buffer = io.StringIO()
    if tee:
        sys.stdout = TeeOutput(sys.__stdout__, buffer)
    else:
        sys.stdout = buffer
    try:
        func()
    finally:
        sys.stdout = sys.__stdout__
    return buffer.getvalue()
    
def merge(headless: bool, local: bool, chromedriver_path: str, firefox: bool = False):
    global username, password, mail_user, mail_pass

    if firefox:
        options = webdriver.FirefoxOptions()
        if headless:
            options.add_argument("-headless")
        driver = webdriver.Firefox(
            service=FirefoxService(executable_path=shutil.which("geckodriver")),
            options=options,
        )
    else:
        driver = make_chrome_driver(headless, chromedriver_path)

    run_missions(driver, local)


def make_chrome_driver(headless, chromedriver_path):
    # 模拟浏览器打开网站
    chrome_options = webdriver.ChromeOptions()
    if headless:
        chrome_options.add_argument('--headless=new')
        chrome_options.add_argument('--disable-gpu')
    chrome_options.add_argument('--no-sandbox')
    chrome_options.add_argument('--disable-dev-shm-usage')
    # 关闭 GCM/推送等后台网络，避免 DEPRECATED_ENDPOINT 等无关报错刷屏
    chrome_options.add_argument('--disable-background-networking')
    chrome_options.add_argument('--disable-sync')
    chrome_options.add_argument('--disable-default-apps')
    
    service = Service(executable_path=chromedriver_path)
    return webdriver.Chrome(service=service, options=chrome_options)


def run_missions(driver, local):
    beijing_tz = timezone(timedelta(hours=8))
    now_str = datetime.now(beijing_tz).strftime("%Y-%m-%d %H:%M:%S")
    if local:
        print(f"=== Script for {username} started at {now_str} locally===")
    else:
        print(f"=== Script for {username} started at {now_str} remotely===")

    try:
        for attempt in range(3):
            if login(driver):
                break
            if attempt < 2:
                print("重新尝试登录...")
                sleep(5)
        else:
            print("登录三次均未成功，结束本次任务。")
            return

        initial_money = getMoney(driver)
        signin(driver)
        question(driver)
        lottery(driver)
        final_money = getMoney(driver)
        print(f"金钱变化：{initial_money} -> {final_money}。")
    finally:
        driver.quit()

def main():
    global username, password, mail_user, mail_pass, api_key

    parser = argparse.ArgumentParser()
    parser.add_argument('--local', action='store_true', help='Use local config and chromedriver path')
    parser.add_argument('--headless', action='store_true', help='Enable headless mode')
    parser.add_argument('--firefox', action='store_true', help='Use Firefox and geckodriver')
    parser.add_argument('--account', type=int, choices=(1, 2), default=1,
                        help='Select a local account from config.json')
    args = parser.parse_args()
    if args.account == 2 and not args.local:
        parser.error("--account 2 requires --local")
    # args.local = True
    # 配置加载
    try:
        if args.local:
            base_dir = os.path.dirname(os.path.abspath(__file__))
            linux_driver_dir = os.path.join(base_dir, "chromedriver-linux64")
            win_driver_dir = os.path.join(base_dir, "chromedriver-win64")

            if args.firefox:
                chromedriver_path = None
            elif os.path.exists(linux_driver_dir):
                chromedriver_path = os.path.join(linux_driver_dir, "chromedriver")
            elif os.path.exists(win_driver_dir):
                chromedriver_path = os.path.join(win_driver_dir, "chromedriver.exe")
            else:
                raise FileNotFoundError("未找到 chromedriver-linux64 或 chromedriver-win64 文件夹")
            
            config_path = os.path.join(base_dir, "config.json")
            with open(config_path, 'r') as f:
                config = json.load(f)
            if args.account == 2:
                username = config['USERNAME2']
                password = config['PASSWORD2']
            elif 'USERNAME' in config or 'PASSWORD' in config:
                username = config['USERNAME']
                password = config['PASSWORD']
            else:
                username = config['USERNAME1']
                password = config['PASSWORD1']
            mail_user = config['MAIL_USERNAME']
            mail_pass = config['MAIL_PASSWORD']
            api_key = config['API_KEY']
        else:
            chromedriver_path = shutil.which("chromedriver")
            username = os.environ['USERNAME']
            password = os.environ['PASSWORD']
            mail_user = os.environ['MAIL_USERNAME']
            mail_pass = os.environ['MAIL_PASSWORD']
            api_key = os.environ['API_KEY']
    except KeyError as e:
        raise Exception(f"Missing required configuration: {e}")

    # merge(headless=args.headless, local=args.local, chromedriver_path=chromedriver_path)
    merge_fn = partial(merge, headless=args.headless, local=args.local,
                       chromedriver_path=chromedriver_path, firefox=args.firefox)
    # local 模式下 tee=True：print 实时显示在控制台，同时写入缓冲区用于发邮件
    output_message = capture_output(merge_fn, tee=args.local)
    sendEmail(output_message)

if __name__ == '__main__':
    main()
