from app.classifiers import Classifier, ProviderFailure
from app.repository import Repository
from app.rules import decision_values, screen_input
from app.schemas import InquiryInput


class TriageService:
    def __init__(self, repository: Repository, classifier: Classifier, threshold: float):
        self.repository, self.classifier, self.threshold = repository, classifier, threshold

    def submit(self, payload: InquiryInput):
        created, view = self.repository.reserve(payload)
        if not created:
            return view, 202 if view.status == "processing" else 200
        result, reason = None, screen_input(payload)
        if reason is None:
            try:
                result = self.classifier.classify(payload)
            except ProviderFailure as error:
                reason = error.reason
        return self.repository.finish(view.id, decision_values(result, self.threshold, reason)), 201
