from collections import defaultdict

from sqlalchemy import or_, select, union_all

from ..models import Document, DocumentVersion, Requirement, RequirementPack, RequirementPackDocument
from .deletion import active_filter, requirement_filter
from .processing_tasks import readable_requirements


def requirement_numbers_by_version(db, user, version_ids, *, for_review=False):
    return defaultdict(set, {version_id: {requirement['number'] for requirement in requirements.values()}
                             for version_id, requirements in requirements_by_version(db, user, version_ids, for_review=for_review).items()})


def requirements_by_version(db, user, version_ids, *, for_review=False):
    requirements = defaultdict(dict)
    if not version_ids:
        return requirements

    visible_versions = select(DocumentVersion.id, Requirement.id, Requirement.number, Requirement.title).where(DocumentVersion.id.in_(version_ids))
    # The direct link is document metadata. Reverse links can also come from private requirements.
    direct = (visible_versions.select_from(DocumentVersion)
              .join(Document, Document.id == DocumentVersion.document_id)
              .join(Requirement, Requirement.id == Document.requirement_id)
              .where(requirement_filter()))

    related_scope = readable_requirements(user)
    if for_review:
        related_scope = or_(related_scope, requirement_filter() & (Requirement.owner_id == DocumentVersion.creator_id))
    sources = (visible_versions.select_from(DocumentVersion)
               .join(Requirement, Requirement.source_version_id == DocumentVersion.id)
               .where(related_scope))
    pack_documents = (visible_versions.select_from(DocumentVersion)
                      .join(RequirementPackDocument, RequirementPackDocument.version_id == DocumentVersion.id)
                      .join(RequirementPack, RequirementPack.id == RequirementPackDocument.pack_id)
                      .join(Requirement, Requirement.id == RequirementPack.requirement_id)
                      .where(related_scope, active_filter('requirement_pack', RequirementPack.id)))

    for version_id, requirement_id, number, title in db.execute(union_all(direct, sources, pack_documents)):
        requirements[version_id][requirement_id] = {'id': requirement_id, 'number': number, 'title': title}
    return requirements
