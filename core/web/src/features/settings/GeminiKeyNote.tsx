/** Google's terms treat free and paid Gemini keys differently (https://aistudio.google.com/docs/terms). */
export function GeminiKeyNote() {
  return (
    <div className="settings-note">
      Use a key from a paid Google AI Studio project. With a free key, Google may use what is sent to improve its
      products, and people at Google may read it.
    </div>
  );
}
