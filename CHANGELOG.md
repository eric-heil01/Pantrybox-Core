# Changelog

Notable changes to Pantrybox-Core will be recorded here. This project is in active development and pre-release versions may change as limitations are discovered.

## Unreleased

Initial public-launch preparation:
- Mobile-friendly dashboard, grocery lists, product catalog, inventory, meal planning, recipe library and cooking workflows.
- Reviewed stock additions, consumption and supported inventory transfers.
- Storage location management and measurement support, with documented deletion and compatibility limitations.
- Shared saved lists, JSON portability, per-device dashboard customization and themes.
- Optional, disabled-by-default TRMNL dashboard publishing.
- Step-by-step Docker setup, update and backup guidance, AI-use disclosure and community contribution documents.

**Known limitations:** Grocy remains a separate dependency. Automated checks use mock/synthetic data and do not establish live Grocy compatibility. The current interface does not require an independent application login; keep it on an authorized private network. Recipe/location deletion is intentionally constrained. For technical context and verification requirements, see [docs/](docs/) and [the roadmap](ROADMAP.md).
