// SPDX-License-Identifier: MIT
pragma solidity ^0.8.28;

/**
 * @title AuraTraceRegistry
 * @notice Tamper-evident botanical traceability registry for AURA TRACE.
 * @dev Stores identifiers, supply-chain state transitions, and SHA-256 (bytes32)
 *      record fingerprints on-chain. Rich metadata, GPS coordinates, photos,
 *      inventory quantities, and lab reports remain off-chain in MySQL 8.4.
 */
contract AuraTraceRegistry {
    // -------------------------------------------------------------------------
    // Roles & Enums
    // -------------------------------------------------------------------------

    enum Role {
        None,
        Administrator,
        FarmerCollector,
        Transporter,
        Processor,
        QualityInspector,
        Manufacturer
    }

    enum BatchStatus {
        Collected,
        InTransit,
        Processing,
        QualityInspected,
        Manufactured
    }

    enum QualityState {
        Pending,
        Approved,
        Rejected
    }

    enum EventType {
        BatchRegistered,
        CustodyTransferred,
        ProcessingRecorded,
        QualityApproved,
        QualityRejected,
        ProductRegistered,
        CorrectionAppended
    }

    // -------------------------------------------------------------------------
    // Structs
    // -------------------------------------------------------------------------

    struct HerbBatch {
        string batchId;
        string herbCode;
        address collector;
        address currentCustodian;
        BatchStatus status;
        QualityState qualityState;
        bytes32 initialHash;
        bytes32 latestHash;
        uint256 registeredAt;
        bool exists;
    }

    struct SupplyEvent {
        string eventId;
        string batchId;
        EventType eventType;
        address actor;
        address relatedAccount;
        bytes32 dataHash;
        bytes32 previousHash;
        uint256 timestamp;
        string note;
        bool exists;
    }

    struct ProductRecord {
        string productId;
        string eventId;
        address manufacturer;
        string[] sourceBatchIds;
        bytes32 dataHash;
        uint256 registeredAt;
        bool exists;
    }

    // -------------------------------------------------------------------------
    // State Storage
    // -------------------------------------------------------------------------

    address public admin;
    uint256 public totalBatches;
    uint256 public totalEvents;
    uint256 public totalProducts;

    mapping(address => Role) public roles;
    mapping(address => bool) public authorizedAccounts;

    mapping(bytes32 => HerbBatch) private batches;
    mapping(bytes32 => SupplyEvent) private eventsById;
    mapping(bytes32 => string[]) private batchEventIds;
    mapping(bytes32 => ProductRecord) private products;
    mapping(bytes32 => string[]) private batchProductIds;

    // -------------------------------------------------------------------------
    // Events
    // -------------------------------------------------------------------------

    event AccountAuthorizationUpdated(
        address indexed account,
        Role indexed role,
        bool authorized,
        address indexed updatedBy,
        uint256 timestamp
    );

    event HerbBatchRegistered(
        string indexed batchIdIndexed,
        string batchId,
        string eventId,
        string herbCode,
        address indexed collector,
        bytes32 dataHash,
        uint256 timestamp
    );

    event CustodyTransferred(
        string indexed batchIdIndexed,
        string batchId,
        string eventId,
        address indexed fromCustodian,
        address indexed toCustodian,
        bytes32 dataHash,
        uint256 timestamp
    );

    event ProcessingRecorded(
        string indexed batchIdIndexed,
        string batchId,
        string eventId,
        address indexed processor,
        string processType,
        bytes32 dataHash,
        uint256 timestamp
    );

    event QualityInspected(
        string indexed batchIdIndexed,
        string batchId,
        string eventId,
        address indexed inspector,
        bool approved,
        bytes32 dataHash,
        uint256 timestamp
    );

    event ProductRegistered(
        string indexed productIdIndexed,
        string productId,
        string eventId,
        address indexed manufacturer,
        uint256 sourceBatchCount,
        bytes32 dataHash,
        uint256 timestamp
    );

    event BatchAllocatedToProduct(
        string indexed batchIdIndexed,
        string batchId,
        string productId,
        address indexed manufacturer,
        uint256 timestamp
    );

    event RecordHashAnchored(
        string indexed entityIdIndexed,
        string entityId,
        string eventId,
        EventType indexed eventType,
        bytes32 dataHash,
        address indexed actor,
        uint256 timestamp
    );

    // -------------------------------------------------------------------------
    // Custom Errors
    // -------------------------------------------------------------------------

    error UnauthorizedAdmin();
    error UnauthorizedAccount();
    error InvalidRole();
    error InvalidAddress();
    error CannotRevokePrimaryAdmin();
    error EmptyIdentifier();
    error InvalidHash();
    error DuplicateBatch(string batchId);
    error BatchNotFound(string batchId);
    error DuplicateEvent(string eventId);
    error EventNotFound(string eventId);
    error DuplicateProduct(string productId);
    error ProductNotFound(string productId);
    error UnauthorizedCustodian(address caller, address expectedCustodian);
    error InvalidCustodyRecipient(address recipient);
    error BatchRejectedForProcessing(string batchId);
    error BatchNotQualityApproved(string batchId);
    error EmptySourceBatches();
    error DuplicateSourceBatchInProduct(string batchId);

    // -------------------------------------------------------------------------
    // Modifiers
    // -------------------------------------------------------------------------

    modifier onlyAdmin() {
        if (!authorizedAccounts[msg.sender] || roles[msg.sender] != Role.Administrator) {
            revert UnauthorizedAdmin();
        }
        _;
    }

    modifier onlyAuthorizedRole(Role requiredRole) {
        if (!authorizedAccounts[msg.sender] || roles[msg.sender] != requiredRole) {
            revert UnauthorizedAccount();
        }
        _;
    }

    modifier onlyAuthorized() {
        if (!authorizedAccounts[msg.sender] || roles[msg.sender] == Role.None) {
            revert UnauthorizedAccount();
        }
        _;
    }

    // -------------------------------------------------------------------------
    // Constructor
    // -------------------------------------------------------------------------

    constructor() {
        admin = msg.sender;
        roles[msg.sender] = Role.Administrator;
        authorizedAccounts[msg.sender] = true;

        emit AccountAuthorizationUpdated(
            msg.sender,
            Role.Administrator,
            true,
            msg.sender,
            block.timestamp
        );
    }

    // -------------------------------------------------------------------------
    // Account & Role Management
    // -------------------------------------------------------------------------

    function registerAccount(address account, Role role) external onlyAdmin {
        if (account == address(0)) revert InvalidAddress();
        if (role == Role.None) revert InvalidRole();

        roles[account] = role;
        authorizedAccounts[account] = true;

        emit AccountAuthorizationUpdated(
            account,
            role,
            true,
            msg.sender,
            block.timestamp
        );
    }

    function revokeAccount(address account) external onlyAdmin {
        if (account == address(0)) revert InvalidAddress();
        if (account == admin) revert CannotRevokePrimaryAdmin();

        Role previousRole = roles[account];
        authorizedAccounts[account] = false;

        emit AccountAuthorizationUpdated(
            account,
            previousRole,
            false,
            msg.sender,
            block.timestamp
        );
    }

    function getAccountRole(address account) external view returns (Role role, bool isAuthorized) {
        return (roles[account], authorizedAccounts[account]);
    }

    // -------------------------------------------------------------------------
    // Supply Chain State & Hash Anchoring Functions
    // -------------------------------------------------------------------------

    function registerHerbBatch(
        string calldata batchId,
        string calldata eventId,
        string calldata herbCode,
        bytes32 dataHash
    ) external onlyAuthorizedRole(Role.FarmerCollector) {
        _requireNonEmpty(batchId);
        _requireNonEmpty(eventId);
        _requireNonEmpty(herbCode);
        _requireValidHash(dataHash);

        bytes32 batchKey = _key(batchId);
        bytes32 eventKey = _key(eventId);

        if (batches[batchKey].exists) revert DuplicateBatch(batchId);
        if (eventsById[eventKey].exists) revert DuplicateEvent(eventId);

        batches[batchKey] = HerbBatch({
            batchId: batchId,
            herbCode: herbCode,
            collector: msg.sender,
            currentCustodian: msg.sender,
            status: BatchStatus.Collected,
            qualityState: QualityState.Pending,
            initialHash: dataHash,
            latestHash: dataHash,
            registeredAt: block.timestamp,
            exists: true
        });
        totalBatches += 1;

        _appendBatchEvent(
            batchKey,
            eventKey,
            eventId,
            batchId,
            EventType.BatchRegistered,
            msg.sender,
            msg.sender,
            dataHash,
            bytes32(0),
            "INITIAL_COLLECTION"
        );

        emit HerbBatchRegistered(
            batchId,
            batchId,
            eventId,
            herbCode,
            msg.sender,
            dataHash,
            block.timestamp
        );
    }

    function recordCustodyTransfer(
        string calldata batchId,
        string calldata eventId,
        address toCustodian,
        bytes32 dataHash,
        string calldata note
    ) external onlyAuthorized {
        _requireNonEmpty(batchId);
        _requireNonEmpty(eventId);
        _requireValidHash(dataHash);

        bytes32 batchKey = _key(batchId);
        bytes32 eventKey = _key(eventId);

        HerbBatch storage batch = batches[batchKey];
        if (!batch.exists) revert BatchNotFound(batchId);
        if (eventsById[eventKey].exists) revert DuplicateEvent(eventId);

        if (batch.currentCustodian != msg.sender) {
            revert UnauthorizedCustodian(msg.sender, batch.currentCustodian);
        }
        if (
            toCustodian == address(0) ||
            toCustodian == msg.sender ||
            !authorizedAccounts[toCustodian] ||
            roles[toCustodian] == Role.None
        ) {
            revert InvalidCustodyRecipient(toCustodian);
        }

        address previousCustodian = batch.currentCustodian;
        bytes32 prevHash = batch.latestHash;

        batch.currentCustodian = toCustodian;
        if (batch.status == BatchStatus.Collected || batch.status == BatchStatus.Processing) {
            batch.status = BatchStatus.InTransit;
        }
        batch.latestHash = dataHash;

        _appendBatchEvent(
            batchKey,
            eventKey,
            eventId,
            batchId,
            EventType.CustodyTransferred,
            msg.sender,
            toCustodian,
            dataHash,
            prevHash,
            note
        );

        emit CustodyTransferred(
            batchId,
            batchId,
            eventId,
            previousCustodian,
            toCustodian,
            dataHash,
            block.timestamp
        );
    }

    function recordProcessing(
        string calldata batchId,
        string calldata eventId,
        string calldata processType,
        bytes32 dataHash,
        string calldata note
    ) external onlyAuthorizedRole(Role.Processor) {
        _requireNonEmpty(batchId);
        _requireNonEmpty(eventId);
        _requireNonEmpty(processType);
        _requireValidHash(dataHash);

        bytes32 batchKey = _key(batchId);
        bytes32 eventKey = _key(eventId);

        HerbBatch storage batch = batches[batchKey];
        if (!batch.exists) revert BatchNotFound(batchId);
        if (eventsById[eventKey].exists) revert DuplicateEvent(eventId);

        if (batch.currentCustodian != msg.sender) {
            revert UnauthorizedCustodian(msg.sender, batch.currentCustodian);
        }
        if (batch.qualityState == QualityState.Rejected) {
            revert BatchRejectedForProcessing(batchId);
        }

        bytes32 prevHash = batch.latestHash;
        batch.status = BatchStatus.Processing;
        batch.latestHash = dataHash;

        _appendBatchEvent(
            batchKey,
            eventKey,
            eventId,
            batchId,
            EventType.ProcessingRecorded,
            msg.sender,
            msg.sender,
            dataHash,
            prevHash,
            note
        );

        emit ProcessingRecorded(
            batchId,
            batchId,
            eventId,
            msg.sender,
            processType,
            dataHash,
            block.timestamp
        );
    }

    function recordQualityInspection(
        string calldata batchId,
        string calldata eventId,
        bool approved,
        bytes32 dataHash,
        string calldata note
    ) external onlyAuthorizedRole(Role.QualityInspector) {
        _requireNonEmpty(batchId);
        _requireNonEmpty(eventId);
        _requireValidHash(dataHash);

        bytes32 batchKey = _key(batchId);
        bytes32 eventKey = _key(eventId);

        HerbBatch storage batch = batches[batchKey];
        if (!batch.exists) revert BatchNotFound(batchId);
        if (eventsById[eventKey].exists) revert DuplicateEvent(eventId);

        bytes32 prevHash = batch.latestHash;
        batch.status = BatchStatus.QualityInspected;
        batch.qualityState = approved ? QualityState.Approved : QualityState.Rejected;
        batch.latestHash = dataHash;

        EventType evType = approved ? EventType.QualityApproved : EventType.QualityRejected;

        _appendBatchEvent(
            batchKey,
            eventKey,
            eventId,
            batchId,
            evType,
            msg.sender,
            batch.currentCustodian,
            dataHash,
            prevHash,
            note
        );

        emit QualityInspected(
            batchId,
            batchId,
            eventId,
            msg.sender,
            approved,
            dataHash,
            block.timestamp
        );
    }

    /**
     * @notice Anchor a finished Ayurvedic product formulated from QA-approved batches held by msg.sender.
     * @dev Partial vs full decimal stock allocation is governed off-chain in MySQL (`available_quantity`);
     *      on-chain `BatchStatus.Manufactured` denotes manufacturing allocation has occurred and still
     *      allows subsequent products to reference remaining approved quantity from the same batch.
     */
    function registerProduct(
        string calldata productId,
        string calldata eventId,
        string[] calldata sourceBatchIds,
        bytes32 dataHash
    ) external onlyAuthorizedRole(Role.Manufacturer) {
        _requireNonEmpty(productId);
        _requireNonEmpty(eventId);
        _requireValidHash(dataHash);
        if (sourceBatchIds.length == 0) revert EmptySourceBatches();

        bytes32 productKey = _key(productId);
        bytes32 eventKey = _key(eventId);

        if (products[productKey].exists) revert DuplicateProduct(productId);
        if (eventsById[eventKey].exists) revert DuplicateEvent(eventId);

        uint256 count = sourceBatchIds.length;
        for (uint256 i = 0; i < count; i++) {
            _requireNonEmpty(sourceBatchIds[i]);
            bytes32 bKey = _key(sourceBatchIds[i]);
            HerbBatch storage batch = batches[bKey];
            if (!batch.exists) revert BatchNotFound(sourceBatchIds[i]);
            if (batch.currentCustodian != msg.sender) {
                revert UnauthorizedCustodian(msg.sender, batch.currentCustodian);
            }
            if (batch.qualityState != QualityState.Approved) {
                revert BatchNotQualityApproved(sourceBatchIds[i]);
            }

            for (uint256 j = i + 1; j < count; j++) {
                if (bKey == _key(sourceBatchIds[j])) {
                    revert DuplicateSourceBatchInProduct(sourceBatchIds[i]);
                }
            }

            batch.status = BatchStatus.Manufactured;
            batchProductIds[bKey].push(productId);
            emit BatchAllocatedToProduct(
                sourceBatchIds[i],
                sourceBatchIds[i],
                productId,
                msg.sender,
                block.timestamp
            );
        }

        ProductRecord storage product = products[productKey];
        product.productId = productId;
        product.eventId = eventId;
        product.manufacturer = msg.sender;
        product.dataHash = dataHash;
        product.registeredAt = block.timestamp;
        product.exists = true;

        for (uint256 i = 0; i < count; i++) {
            product.sourceBatchIds.push(sourceBatchIds[i]);
        }
        totalProducts += 1;

        eventsById[eventKey] = SupplyEvent({
            eventId: eventId,
            batchId: productId,
            eventType: EventType.ProductRegistered,
            actor: msg.sender,
            relatedAccount: msg.sender,
            dataHash: dataHash,
            previousHash: bytes32(0),
            timestamp: block.timestamp,
            note: "PRODUCT_MANUFACTURED",
            exists: true
        });
        totalEvents += 1;

        emit ProductRegistered(
            productId,
            productId,
            eventId,
            msg.sender,
            count,
            dataHash,
            block.timestamp
        );

        emit RecordHashAnchored(
            productId,
            productId,
            eventId,
            EventType.ProductRegistered,
            dataHash,
            msg.sender,
            block.timestamp
        );
    }

    /**
     * @notice Append a correction event without overwriting historical records.
     */
    function appendCorrectionEvent(
        string calldata batchId,
        string calldata eventId,
        string calldata correctedEventId,
        bytes32 newDataHash,
        string calldata reason
    ) external onlyAuthorized {
        _requireNonEmpty(batchId);
        _requireNonEmpty(eventId);
        _requireNonEmpty(correctedEventId);
        _requireNonEmpty(reason);
        _requireValidHash(newDataHash);

        bytes32 batchKey = _key(batchId);
        bytes32 eventKey = _key(eventId);
        bytes32 targetKey = _key(correctedEventId);

        HerbBatch storage batch = batches[batchKey];
        if (!batch.exists) revert BatchNotFound(batchId);
        if (eventsById[eventKey].exists) revert DuplicateEvent(eventId);
        if (!eventsById[targetKey].exists) revert EventNotFound(correctedEventId);

        if (batch.currentCustodian != msg.sender && roles[msg.sender] != Role.Administrator) {
            revert UnauthorizedCustodian(msg.sender, batch.currentCustodian);
        }

        bytes32 prevHash = batch.latestHash;
        batch.latestHash = newDataHash;

        _appendBatchEvent(
            batchKey,
            eventKey,
            eventId,
            batchId,
            EventType.CorrectionAppended,
            msg.sender,
            batch.currentCustodian,
            newDataHash,
            prevHash,
            string.concat("CORRECTION_FOR:", correctedEventId, "|", reason)
        );
    }

    // -------------------------------------------------------------------------
    // Public Consumer & Audit Read / Verification Functions
    // -------------------------------------------------------------------------

    function getBatch(string calldata batchId)
        external
        view
        returns (
            string memory id,
            string memory herbCode,
            address collector,
            address currentCustodian,
            BatchStatus status,
            QualityState qualityState,
            bytes32 initialHash,
            bytes32 latestHash,
            uint256 registeredAt
        )
    {
        HerbBatch storage batch = batches[_key(batchId)];
        if (!batch.exists) revert BatchNotFound(batchId);
        return (
            batch.batchId,
            batch.herbCode,
            batch.collector,
            batch.currentCustodian,
            batch.status,
            batch.qualityState,
            batch.initialHash,
            batch.latestHash,
            batch.registeredAt
        );
    }

    function getBatchEventIds(string calldata batchId) external view returns (string[] memory) {
        bytes32 batchKey = _key(batchId);
        if (!batches[batchKey].exists) revert BatchNotFound(batchId);
        return batchEventIds[batchKey];
    }

    function getBatchEventCount(string calldata batchId) external view returns (uint256) {
        bytes32 batchKey = _key(batchId);
        if (!batches[batchKey].exists) revert BatchNotFound(batchId);
        return batchEventIds[batchKey].length;
    }

    function getBatchProductIds(string calldata batchId) external view returns (string[] memory) {
        bytes32 batchKey = _key(batchId);
        if (!batches[batchKey].exists) revert BatchNotFound(batchId);
        return batchProductIds[batchKey];
    }

    function getSupplyEvent(string calldata eventId)
        external
        view
        returns (
            string memory id,
            string memory batchId,
            EventType eventType,
            address actor,
            address relatedAccount,
            bytes32 dataHash,
            bytes32 previousHash,
            uint256 timestamp,
            string memory note
        )
    {
        SupplyEvent storage ev = eventsById[_key(eventId)];
        if (!ev.exists) revert EventNotFound(eventId);
        return (
            ev.eventId,
            ev.batchId,
            ev.eventType,
            ev.actor,
            ev.relatedAccount,
            ev.dataHash,
            ev.previousHash,
            ev.timestamp,
            ev.note
        );
    }

    function getProduct(string calldata productId)
        external
        view
        returns (
            string memory id,
            string memory eventId,
            address manufacturer,
            string[] memory sourceBatchIds,
            bytes32 dataHash,
            uint256 registeredAt
        )
    {
        ProductRecord storage product = products[_key(productId)];
        if (!product.exists) revert ProductNotFound(productId);
        return (
            product.productId,
            product.eventId,
            product.manufacturer,
            product.sourceBatchIds,
            product.dataHash,
            product.registeredAt
        );
    }

    function verifyBatchLatestHash(string calldata batchId, bytes32 candidateHash)
        external
        view
        returns (bool matches, bytes32 committedHash)
    {
        HerbBatch storage batch = batches[_key(batchId)];
        if (!batch.exists) revert BatchNotFound(batchId);
        return (batch.latestHash == candidateHash, batch.latestHash);
    }

    function verifyEventHash(string calldata eventId, bytes32 candidateHash)
        external
        view
        returns (bool matches, bytes32 committedHash)
    {
        SupplyEvent storage ev = eventsById[_key(eventId)];
        if (!ev.exists) revert EventNotFound(eventId);
        return (ev.dataHash == candidateHash, ev.dataHash);
    }

    function verifyProductHash(string calldata productId, bytes32 candidateHash)
        external
        view
        returns (bool matches, bytes32 committedHash)
    {
        ProductRecord storage product = products[_key(productId)];
        if (!product.exists) revert ProductNotFound(productId);
        return (product.dataHash == candidateHash, product.dataHash);
    }

    function getTotalCounts()
        external
        view
        returns (uint256 batchesCount, uint256 eventsCount, uint256 productsCount)
    {
        return (totalBatches, totalEvents, totalProducts);
    }

    // -------------------------------------------------------------------------
    // Internal Helpers
    // -------------------------------------------------------------------------

    function _appendBatchEvent(
        bytes32 batchKey,
        bytes32 eventKey,
        string memory eventId,
        string memory batchId,
        EventType eventType,
        address actor,
        address relatedAccount,
        bytes32 dataHash,
        bytes32 previousHash,
        string memory note
    ) internal {
        eventsById[eventKey] = SupplyEvent({
            eventId: eventId,
            batchId: batchId,
            eventType: eventType,
            actor: actor,
            relatedAccount: relatedAccount,
            dataHash: dataHash,
            previousHash: previousHash,
            timestamp: block.timestamp,
            note: note,
            exists: true
        });

        batchEventIds[batchKey].push(eventId);
        totalEvents += 1;

        emit RecordHashAnchored(
            batchId,
            batchId,
            eventId,
            eventType,
            dataHash,
            actor,
            block.timestamp
        );
    }

    function _key(string memory value) internal pure returns (bytes32) {
        return keccak256(bytes(value));
    }

    function _requireNonEmpty(string memory value) internal pure {
        if (bytes(value).length == 0) revert EmptyIdentifier();
    }

    function _requireValidHash(bytes32 value) internal pure {
        if (value == bytes32(0)) revert InvalidHash();
    }
}
