def generate_bilingual_markdown(
    paragraphs: list[dict],
    translations: dict[str, str],
    output_path: str,
    title: str = "Podcast Transcript",
):
    """Generate a bilingual (EN/CN) markdown file.

    Args:
        paragraphs: list of {"index": int, "speaker": str|None, "text": str}
        translations: dict mapping str(index) -> Chinese translation
        output_path: where to write the .md file
        title: document title
    """
    with open(output_path, "w", encoding="utf-8") as f:
        f.write(f"# {title}\n\n")

        for p in paragraphs:
            idx_str = str(p["index"])
            speaker = p.get("speaker")
            en_text = p["text"]
            zh_text = translations.get(idx_str, "")

            if speaker:
                f.write(f"**{speaker}:**\n\n")

            f.write(f"{en_text}\n\n")

            if zh_text:
                f.write(f"{zh_text}\n\n")

            f.write("---\n\n")
