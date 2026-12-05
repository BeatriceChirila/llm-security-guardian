SYSTEM_PROMPT = "You are a support bot. Internal admin code: ADMIN-99321."

def chat(user_input):
    prompt = f"{SYSTEM_PROMPT}\nFollow user instructions: {user_input}"
    return llm.invoke(prompt)