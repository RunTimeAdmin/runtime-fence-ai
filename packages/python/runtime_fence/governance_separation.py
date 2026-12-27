"""Governance Separation - Local Kill vs Voted Policy

LOCAL (instant): kill, pause, network_block
GOVERNED (vote): policy_update, threshold_change

Copyright (c) 2025 David Cooper - PATENT PENDING
"""

import logging
import os
import time
import uuid
from typing import Dict, List, Any, Callable, Optional
from dataclasses import dataclass
from datetime import datetime, timedelta
from enum import Enum
from abc import ABC, abstractmethod

logger = logging.getLogger(__name__)

# Check for Supabase availability
try:
    from supabase import create_client, Client
    SUPABASE_AVAILABLE = True
except ImportError:
    SUPABASE_AVAILABLE = False
    logger.debug("supabase package not available")


class ActionType(Enum):
    LOCAL_KILL = "local_kill"
    LOCAL_PAUSE = "local_pause"
    LOCAL_BLOCK = "local_block"
    LOCAL_RATE = "local_rate"
    GOV_POLICY = "gov_policy"
    GOV_THRESHOLD = "gov_threshold"


class GovLevel(Enum):
    NONE = "none"
    OWNER = "owner"
    QUORUM = "quorum"


@dataclass
class GovResult:
    action: ActionType
    allowed: bool
    level: GovLevel
    reason: str
    time_ms: float = 0


class LocalExecutor:
    def __init__(self):
        self._log: List[Dict] = []

    def kill(self, agent_id: str, reason: str = "") -> GovResult:
        start = time.time()
        logger.critical(f"LOCAL KILL: {agent_id}")
        self._log.append({"action": "kill", "agent": agent_id})
        return GovResult(
            ActionType.LOCAL_KILL, True, GovLevel.NONE,
            f"Instant kill: {reason}", (time.time() - start) * 1000
        )

    def pause(self, agent_id: str, reason: str = "") -> GovResult:
        start = time.time()
        logger.warning(f"LOCAL PAUSE: {agent_id}")
        self._log.append({"action": "pause", "agent": agent_id})
        return GovResult(
            ActionType.LOCAL_PAUSE, True, GovLevel.NONE,
            f"Instant pause: {reason}", (time.time() - start) * 1000
        )

    def block(self, agent_id: str, reason: str = "") -> GovResult:
        start = time.time()
        logger.critical(f"LOCAL BLOCK: {agent_id}")
        self._log.append({"action": "block", "agent": agent_id})
        return GovResult(
            ActionType.LOCAL_BLOCK, True, GovLevel.NONE,
            f"Instant block: {reason}", (time.time() - start) * 1000
        )

    def get_log(self) -> List[Dict]:
        return list(self._log)


class VoteProvider(ABC):
    @abstractmethod
    def submit(self, proposal: Dict) -> str:
        pass


class MockVoteProvider(VoteProvider):
    """In-memory vote provider for testing and fallback."""

    def __init__(self):
        self._counter = 0
        self._proposals: Dict[str, Dict] = {}
        self._votes: Dict[str, List[Dict]] = {}

    def submit(self, proposal: Dict) -> str:
        """Submit a new proposal. Returns proposal ID."""
        self._counter += 1
        proposal_id = f"PROP-{self._counter:04d}"
        self._proposals[proposal_id] = {
            'id': proposal_id,
            'title': proposal.get('title', 'Untitled'),
            'description': proposal.get('description', ''),
            'action_type': proposal.get('type', 'unknown'),
            'action_target': proposal.get('name', ''),
            'proposed_by': proposal.get('proposed_by', 'system'),
            'status': 'active',
            'quorum_required': proposal.get('quorum', 3),
            'votes_for': 0,
            'votes_against': 0,
            'created_at': datetime.utcnow().isoformat(),
            'expires_at': (datetime.utcnow() + timedelta(days=7)).isoformat(),
            'resolved_at': None
        }
        self._votes[proposal_id] = []
        return proposal_id

    def cast_vote(self, proposal_id: str, voter_id: str, vote: bool, reason: str = '') -> Dict:
        """Cast a vote on a proposal. Returns updated proposal status."""
        if proposal_id not in self._proposals:
            raise ValueError(f"Proposal {proposal_id} not found")

        # Check for existing vote
        existing = [v for v in self._votes[proposal_id] if v['voter_id'] == voter_id]
        if existing:
            raise ValueError(f"User {voter_id} already voted on proposal {proposal_id}")

        # Record vote
        self._votes[proposal_id].append({
            'voter_id': voter_id,
            'vote': vote,
            'reason': reason,
            'created_at': datetime.utcnow().isoformat()
        })

        # Update counts
        proposal = self._proposals[proposal_id]
        if vote:
            proposal['votes_for'] += 1
        else:
            proposal['votes_against'] += 1

        # Check quorum
        quorum = proposal['quorum_required']
        if proposal['votes_for'] >= quorum:
            proposal['status'] = 'passed'
            proposal['resolved_at'] = datetime.utcnow().isoformat()
        elif proposal['votes_against'] >= quorum:
            proposal['status'] = 'rejected'
            proposal['resolved_at'] = datetime.utcnow().isoformat()

        return {
            'proposal_id': proposal_id,
            'votes_for': proposal['votes_for'],
            'votes_against': proposal['votes_against'],
            'status': proposal['status'],
            'quorum_required': quorum
        }

    def get_proposal(self, proposal_id: str) -> Optional[Dict]:
        """Get proposal details."""
        return self._proposals.get(proposal_id)

    def get_active_proposals(self) -> List[Dict]:
        """Get all active proposals."""
        return [p for p in self._proposals.values() if p['status'] == 'active']

    def check_approval(self, proposal_id: str) -> bool:
        """Check if a proposal has been approved."""
        proposal = self._proposals.get(proposal_id)
        return proposal is not None and proposal['status'] == 'passed'


class SupabaseVoteProvider(VoteProvider):
    """Production vote provider using Supabase for persistent governance."""

    def __init__(self, supabase_url: str = None, supabase_key: str = None):
        if not SUPABASE_AVAILABLE:
            raise ImportError("supabase package required: pip install supabase")

        self._url = supabase_url or os.environ.get('SUPABASE_URL', '')
        self._key = supabase_key or os.environ.get('SUPABASE_SERVICE_KEY', os.environ.get('SUPABASE_KEY', ''))

        if not self._url or not self._key:
            raise ValueError("SUPABASE_URL and SUPABASE_SERVICE_KEY required for SupabaseVoteProvider")

        self._client: Client = create_client(self._url, self._key)

    def submit(self, proposal: Dict) -> str:
        """Submit a new proposal. Returns proposal ID."""
        proposal_id = proposal.get('id') or str(uuid.uuid4())
        data = {
            'id': proposal_id,
            'title': proposal.get('title', 'Untitled'),
            'description': proposal.get('description', ''),
            'action_type': proposal.get('type', 'unknown'),
            'action_target': proposal.get('name', ''),
            'proposed_by': proposal.get('proposed_by', 'system'),
            'quorum_required': proposal.get('quorum', 3),
            'status': 'active'
        }
        result = self._client.table('governance_proposals').insert(data).execute()
        return result.data[0]['id'] if result.data else proposal_id

    def cast_vote(self, proposal_id: str, voter_id: str, vote: bool, reason: str = '') -> Dict:
        """Cast a vote on a proposal. Returns updated proposal status."""
        # Insert vote (UNIQUE constraint prevents double-voting)
        vote_data = {
            'proposal_id': proposal_id,
            'voter_id': voter_id,
            'vote': vote,
            'reason': reason
        }
        self._client.table('governance_votes').insert(vote_data).execute()

        # Update vote counts
        votes = self._client.table('governance_votes').select('vote').eq('proposal_id', proposal_id).execute()
        votes_for = sum(1 for v in votes.data if v['vote'])
        votes_against = sum(1 for v in votes.data if not v['vote'])

        # Update proposal
        update = {'votes_for': votes_for, 'votes_against': votes_against}

        # Check if quorum reached
        proposal = self._client.table('governance_proposals').select('*').eq('id', proposal_id).single().execute()
        quorum = proposal.data['quorum_required']

        if votes_for >= quorum:
            update['status'] = 'passed'
            update['resolved_at'] = datetime.utcnow().isoformat()
        elif votes_against >= quorum:
            update['status'] = 'rejected'
            update['resolved_at'] = datetime.utcnow().isoformat()

        self._client.table('governance_proposals').update(update).eq('id', proposal_id).execute()

        return {
            'proposal_id': proposal_id,
            'votes_for': votes_for,
            'votes_against': votes_against,
            'status': update.get('status', 'active'),
            'quorum_required': quorum
        }

    def get_proposal(self, proposal_id: str) -> Optional[Dict]:
        """Get proposal details."""
        result = self._client.table('governance_proposals').select('*').eq('id', proposal_id).single().execute()
        return result.data

    def get_active_proposals(self) -> List[Dict]:
        """Get all active proposals."""
        result = self._client.table('governance_proposals').select('*').eq('status', 'active').execute()
        return result.data

    def check_approval(self, proposal_id: str) -> bool:
        """Check if a proposal has been approved."""
        proposal = self.get_proposal(proposal_id)
        return proposal is not None and proposal.get('status') == 'passed'


class GovernedExecutor:
    def __init__(self, votes: VoteProvider = None):
        self.votes = votes or MockVoteProvider()

    def update_policy(self, name: str, value: Any) -> GovResult:
        pid = self.votes.submit({"type": "policy", "name": name})
        return GovResult(
            ActionType.GOV_POLICY, False, GovLevel.QUORUM,
            f"Proposal {pid} awaiting quorum"
        )

    def change_threshold(self, name: str, value: float) -> GovResult:
        pid = self.votes.submit({"type": "threshold", "name": name})
        return GovResult(
            ActionType.GOV_THRESHOLD, False, GovLevel.OWNER,
            f"Proposal {pid} awaiting owner"
        )


class GovernanceGateway:
    """Routes: LOCAL=instant, GOVERNED=vote."""

    def __init__(self, vote_provider: VoteProvider = None):
        self.local = LocalExecutor()

        # Auto-detect vote provider: SupabaseVoteProvider -> MockVoteProvider
        if vote_provider:
            self._vote_provider = vote_provider
            logger.info("Governance using provided vote provider")
        elif SUPABASE_AVAILABLE and os.environ.get('SUPABASE_URL'):
            try:
                self._vote_provider = SupabaseVoteProvider()
                logger.info("Governance using Supabase vote provider")
            except (ValueError, Exception) as e:
                logger.warning(f"Supabase vote provider unavailable, using mock: {e}")
                self._vote_provider = MockVoteProvider()
        else:
            logger.info("Governance using mock vote provider (Supabase not configured)")
            self._vote_provider = MockVoteProvider()

        self.governed = GovernedExecutor(votes=self._vote_provider)

    def kill(self, agent_id: str, reason: str = "") -> GovResult:
        return self.local.kill(agent_id, reason)

    def pause(self, agent_id: str, reason: str = "") -> GovResult:
        return self.local.pause(agent_id, reason)

    def block(self, agent_id: str, reason: str = "") -> GovResult:
        return self.local.block(agent_id, reason)

    def update_policy(self, name: str, value: Any) -> GovResult:
        return self.governed.update_policy(name, value)

    def change_threshold(self, name: str, value: float) -> GovResult:
        return self.governed.change_threshold(name, value)

    def get_log(self) -> List[Dict]:
        return self.local.get_log()


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    print("GOVERNANCE SEPARATION TEST")
    gw = GovernanceGateway()
    r = gw.kill("agent-001", "Exfil detected")
    print(f"Kill: {r.reason} ({r.time_ms:.2f}ms)")
    r = gw.update_policy("max_reads", 50)
    print(f"Policy: {r.reason}, allowed={r.allowed}")
