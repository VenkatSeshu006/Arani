
from core.llm import AraniLLM
import time


def main():
    print("=" * 45)
    print("       ARANI - LOCAL AI CONNECTION TEST")
    print("=" * 45)

    arani_ai = AraniLLM()

    prompt = "Explain what you are in one short sentence."

    print("\nSending prompt to local AI...\n")

    start = time.perf_counter()

    answer = arani_ai.generate(
        prompt=prompt,
        max_tokens=100,
    )

    elapsed = time.perf_counter() - start

    print("-" * 45)
    print("ARANI AI:")
    print(answer)
    print("-" * 45)
    print(f"Response time: {elapsed:.2f} seconds")
    print("Connection: SUCCESS")
    print("=" * 45)


if __name__ == "__main__":
    main()
