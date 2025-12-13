import asyncio
from manga_service import get_manga_metadata, get_manga_chapters

async def main():
    manga_id = "pjiB7WpvvOvH5VPsErZV"
    print(f"Checking ID: {manga_id}")
    
    meta = await get_manga_metadata(manga_id)
    print("\n--- Metadata ---")
    print(meta)
    
    if meta:
        print(f"Cover found: {meta.get('cover')}")
    else:
        print("Meta is None")

    print("\n--- Chapters Fallback Check ---")
    chapters = await get_manga_chapters(manga_id)
    if chapters:
        print(f"Found {len(chapters)} chapters.")
        first_ch = chapters[0]
        print(f"First Chapter keys: {first_ch.keys()}")
        print(f"First Chapter Original: {first_ch.get('original')[:1] if first_ch.get('original') else 'None'}")
        print(f"First Chapter WebP: {first_ch.get('webp')[:1] if first_ch.get('webp') else 'None'}")
    else:
        print("No chapters found.")

if __name__ == "__main__":
    asyncio.run(main())
